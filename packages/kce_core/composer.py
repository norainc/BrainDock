"""单域内部能力建议器。受信策略/Registry 由宿主固定，返回均是不可信数据。"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import re
from threading import RLock
import time
from uuid import uuid4

from .capabilities import DEPENDENCY, _permissions
from .errors import KCEError


DEFAULT_BUDGET = dict(max_skills=3, max_tools=3, context_units=4000, max_calls=8)
POLICY_FIELDS = {"domain_id", "harness", "harness_version", "permissions", "approved_capabilities",
    "allowed_licenses", "model_provider", "allowed_model_providers", "access_epoch"}
LIMITATIONS = ["recommendation_only：没有经认证的动态 schema 通道；不声明初始 schema 或 Token 节省",
    "context_units 是计划 JSON 字节与清单估计，读取再按实际响应字节校验；不是模型 Token",
    "仅计本计划；先前 discovery、宿主上下文与模型重试需由宿主另计；无执行授权"]


def _size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _task(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise KCEError("INVALID_ARGUMENT", "任务须为1至1024字符")
    return value.casefold()


def _refs(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 20 or any(
        not isinstance(ref, str) or not DEPENDENCY.fullmatch(ref) for ref in value):
        raise KCEError("INVALID_ARGUMENT", "候选/可选依赖须为至多20个精确版本引用")
    if len(value) != len(set(value)):
        raise KCEError("INVALID_ARGUMENT", "能力引用重复")
    return sorted(value)


def _budget(value):
    value = deepcopy(DEFAULT_BUDGET if value is None else value)
    bounds = dict(max_skills=20, max_tools=20, context_units=64000, max_calls=64)
    if not isinstance(value, dict) or set(value) != set(bounds) or any(
        type(value[key]) is not int or not 0 <= value[key] <= limit for key, limit in bounds.items()):
        raise KCEError("INVALID_ARGUMENT", "预算必须为受限非负整数，且字段完整")
    return value


class CapabilityComposer:
    """不执行能力；内存计划非任务状态，重启后须重新 compose。"""

    def __init__(self, registry, *, policy_lookup, collector=None, clock=time.monotonic, plan_ttl=60):
        if (not callable(policy_lookup) or not callable(clock) or type(plan_ttl) not in (int, float)
            or not math.isfinite(plan_ttl) or not 0 < plan_ttl <= 300):
            raise KCEError("INVALID_ARGUMENT", "需要受信策略、时钟与至多300秒有效期")
        self.registry, self.policy_lookup = registry, policy_lookup
        self.collector, self.clock, self.plan_ttl = collector, clock, plan_ttl
        self._plans, self._lock = {}, RLock()

    def _now(self):
        value = self.clock()
        if type(value) not in (int, float) or not math.isfinite(value):
            raise KCEError("UNAVAILABLE", "受信单调时钟不可用")
        return value

    def _policy(self):
        try:
            policy = deepcopy(self.policy_lookup())
        except Exception:
            raise KCEError("UNAVAILABLE", "受信能力策略不可用") from None
        if not isinstance(policy, dict) or set(policy) != POLICY_FIELDS:
            raise KCEError("FORBIDDEN", "受信能力策略不完整")
        for key in ("domain_id", "harness", "harness_version"):
            if not isinstance(policy[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}", policy[key]):
                raise KCEError("FORBIDDEN", "受信环境身份无效")
        _permissions(policy["permissions"])
        approvals = policy["approved_capabilities"]
        if not isinstance(approvals, dict) or any(not isinstance(key, str) or not isinstance(value, str)
            or not DEPENDENCY.fullmatch(key + "@" + value) for key, value in approvals.items()):
            raise KCEError("FORBIDDEN", "受信批准版本无效")
        for key in ("allowed_licenses", "allowed_model_providers"):
            if not isinstance(policy[key], list) or any(not isinstance(item, str) or not item.strip() for item in policy[key]):
                raise KCEError("FORBIDDEN", "受信许可/模型策略无效")
        provider = policy["model_provider"]
        if provider is not None and (not isinstance(provider, str) or not provider or provider not in policy["allowed_model_providers"]):
            raise KCEError("FORBIDDEN", "模型出口未获所属域许可")
        if type(policy["access_epoch"]) is not int or policy["access_epoch"] < 1:
            raise KCEError("FORBIDDEN", "受信策略版本无效")
        return policy

    def _view(self):
        policy = self._policy()
        catalog = self.registry.catalog()
        if policy["domain_id"] != catalog["domain_id"]:
            raise KCEError("FORBIDDEN", "能力策略与固定域不一致")
        return policy, catalog, {entry["id"]: entry for entry in catalog["capabilities"]}

    def _check(self, policy, source):
        if self._policy() != policy:
            raise KCEError("CONFLICT", "能力策略已变化；须重新选择")
        if self.registry.catalog()["source_sha256"] != source:
            raise KCEError("CONFLICT", "能力来源已变化")
        if self._policy() != policy:
            raise KCEError("CONFLICT", "能力策略已变化；须重新选择")

    @staticmethod
    def _allowed(entry, policy):
        permissions, allowed = entry["permissions"], policy["permissions"]
        levels = {"filesystem": ("none", "read", "write"), "database": ("none", "read-only", "write")}
        return (entry["status"] == "stable" and policy["approved_capabilities"].get(entry["id"]) == entry["version"]
            and entry["license"] in policy["allowed_licenses"]
            and entry["compatibility"].get(policy["harness"]) == "supported"
            and not (permissions["network"] and not allowed["network"])
            and all(order.index(permissions[key]) <= order.index(allowed[key]) for key, order in levels.items()))

    @staticmethod
    def _closure(roots, entries, optional=()):
        pending, graph = list(roots), {}
        while pending:
            identifier = pending.pop()
            if identifier in graph:
                continue
            if identifier not in entries:
                raise KCEError("CONFLICT", "能力依赖缺失")
            entry = entries[identifier]
            refs = entry["required_dependencies"] + [ref for ref in entry["optional_dependencies"] if ref in optional]
            deps = set()
            for ref in refs:
                dep, version = DEPENDENCY.fullmatch(ref).groups()
                if dep not in entries or entries[dep]["version"] != version:
                    raise KCEError("CONFLICT", "能力依赖版本冲突")
                deps.add(dep)
            graph[identifier] = deps
            pending.extend(deps)
        order, remaining = [], {key: set(deps) for key, deps in graph.items()}
        while remaining:
            leaves = sorted(key for key, deps in remaining.items() if not deps)
            if not leaves:
                raise KCEError("CONFLICT", "能力依赖有环")
            order.extend(leaves)
            remaining = {key: deps - set(leaves) for key, deps in remaining.items() if key not in leaves}
        return order

    @staticmethod
    def _matches(task, entry):
        # ASCII 词边界防止 sql 误匹配 nosql；中文短语保留子串匹配。
        return {trigger.casefold() for trigger in entry["triggers"] if re.search(
            (r"(?<![a-z0-9_])" if trigger[:1].isascii() else "") + re.escape(trigger.casefold())
            + (r"(?![a-z0-9_])" if trigger[-1:].isascii() else ""), task)}

    def _candidates(self, task, entries, policy, pool=None):
        result = []
        for identifier, entry in sorted(entries.items()):
            if pool is not None and identifier + "@" + entry["version"] not in pool:
                continue
            matches = self._matches(task, entry)
            if not matches:
                continue
            closure = self._closure([identifier], entries)
            if all(self._allowed(entries[item], policy) for item in closure):
                result.append((identifier, matches, closure))
        return sorted(result, key=lambda item: (-len(item[1]), sum(entries[key]["cost"]["instruction_tokens"] for key in item[2]), item[0]))[:20]

    def _events(self, kind, order, entries, policy, request_id):
        if self.collector is None:
            return True  # 未接观测也必须标降级，不能表示记录成功。
        degraded = False
        for identifier in order:
            event = dict(event_id="evt-" + uuid4().hex, request_id=request_id, domain=policy["domain_id"],
                harness=policy["harness"], event_type="capability." + kind, asset_kind="capability", asset_id=identifier,
                revision=entries[identifier]["version"], occurred_at=datetime.now(timezone.utc).isoformat(),
                evidence_kind="observed", result_code="unknown")
            try:
                callback = getattr(self.collector, "try_record", self.collector)
                if callback(event) is False:
                    degraded = True
            except Exception:
                degraded = True
        return degraded

    @staticmethod
    def _empty(reason):
        return dict(plan_id=None, selected=[], dependency_order=[], mode="recommendation_only", reason=reason,
            fallback="保持原权限，人工静态审查或缩小任务；缺依赖交人工审核，不自动安装；预算需独立批准后重试",
            costs={}, limitations=list(LIMITATIONS), untrusted_data=True)

    def _proposal(self, order, entries, source, requested_mode):
        costs = dict(skills=len(order), tools=0, estimated_calls=1 + len(order) + sum(
            entries[key]["cost"]["estimated_tool_calls"] for key in order),
            instruction_estimate=sum(entries[key]["cost"]["instruction_tokens"] for key in order),
            overhead_units=0, context_units=0, method="utf8-json-bytes-plus-manifest-estimates-not-token-usage")
        result = self._empty("ok")
        result.update(plan_id="plan-" + uuid4().hex, selected=[dict(id=key, version=entries[key]["version"]) for key in order],
            dependency_order=order, costs=costs, fallback=None, source_sha256=source,
            reason="ok", degraded=False, selection_method="trigger-greedy-cover-with-redundancy-pruning",
            requested_mode=requested_mode)
        # 计入自身计量字段长度，收敛后与实际JSON输出一致。
        for _ in range(10):
            overhead = _size(result)
            if costs["overhead_units"] == overhead:
                break
            costs["overhead_units"] = overhead
            costs["context_units"] = overhead + costs["instruction_estimate"]
        return result

    @staticmethod
    def _fits(proposal, budget):
        costs = proposal["costs"]
        return (costs["skills"] <= budget["max_skills"] and costs["tools"] <= budget["max_tools"]
            and costs["estimated_calls"] <= budget["max_calls"] and costs["context_units"] <= budget["context_units"])

    def discover(self, task, *, limit=10):
        task = _task(task)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise KCEError("INVALID_ARGUMENT", "发现上限须为1至20")
        with self._lock:
            policy, catalog, entries = self._view()
            candidates = self._candidates(task, entries, policy)[:limit]
            summaries = [dict(id=key, version=entries[key]["version"], description=entries[key]["description"][:512],
                matched_triggers=sorted(matches)[:20], cost=deepcopy(entries[key]["cost"])) for key, matches, _ in candidates]
            result = dict(candidates=summaries, mode="recommendation_only", reason="ok" if summaries else "no_match",
                fallback="人工静态审查，不自动安装或执行", untrusted_data=True, limitations=list(LIMITATIONS), degraded=False)
            while _size(result) > 16000 and summaries:
                summaries.pop()
            result["reason"] = "ok" if summaries else "no_match"
            result["degraded"] = self._events("discovered", [item["id"] for item in summaries], entries, policy, "req-" + uuid4().hex)
            self._check(policy, catalog["source_sha256"])
            return result

    def compose(self, task, *, budget=None, candidate_ids=None, optional_ids=None, requested_mode="recommendation_only"):
        task, budget, pool, optional = _task(task), _budget(budget), _refs(candidate_ids), _refs(optional_ids) or []
        if not isinstance(requested_mode, str) or requested_mode not in {"recommendation_only", "native_lazy", "proxy_lazy"}:
            raise KCEError("INVALID_ARGUMENT", "能力模式无效")
        with self._lock:
            policy, catalog, entries = self._view()
            for ref in (pool or []) + optional:
                identifier, version = DEPENDENCY.fullmatch(ref).groups()
                if identifier not in entries or entries[identifier]["version"] != version or not self._allowed(entries[identifier], policy):
                    raise KCEError("FORBIDDEN", "请求的固定版本未获准使用")
            candidates = self._candidates(task, entries, policy, pool)
            if not candidates:
                self._check(policy, catalog["source_sha256"])
                return self._empty("no_match")
            uncovered, roots, selected = set().union(*(item[1] for item in candidates)), [], set()
            while uncovered:
                choices = [item for item in candidates if item[1] & uncovered and self._fits(self._proposal(
                    self._closure(roots + [item[0]], entries, optional), entries, catalog["source_sha256"], requested_mode), budget)]
                if not choices:
                    self._check(policy, catalog["source_sha256"])
                    return self._empty("budget_exceeded")
                choice = min(choices, key=lambda item: (-len(item[1] & uncovered),
                    sum(entries[key]["cost"]["instruction_tokens"] for key in set(item[2]) - selected), item[0]))
                roots.append(choice[0])
                selected.update(choice[2])
                uncovered -= choice[1]
            # 移除被其他已选根覆盖的冗余根；不声称全局最优。
            covers = {key: matches for key, matches, _ in candidates}
            target = set().union(*(covers[key] for key in roots))
            for key in reversed(roots[:]):
                others = [item for item in roots if item != key]
                if others and set().union(*(covers[item] for item in others)) == target:
                    roots.remove(key)
            order = self._closure(roots, entries, optional)
            declared = {ref for key in order for ref in entries[key]["optional_dependencies"]}
            if not set(optional) <= declared:
                raise KCEError("INVALID_ARGUMENT", "可选能力未由已选依赖闭包声明")
            if not all(self._allowed(entries[key], policy) for key in order):
                raise KCEError("FORBIDDEN", "依赖闭包未获完整授权")
            result = self._proposal(order, entries, catalog["source_sha256"], requested_mode)
            costs = result["costs"]
            if not self._fits(result, budget):
                self._check(policy, catalog["source_sha256"])
                return self._empty("budget_exceeded")
            now = self._now()
            self._plans = {key: value for key, value in self._plans.items() if value["expires"] > now}
            if len(self._plans) >= 128:
                raise KCEError("UNAVAILABLE", "有效计划已达上限；等待过期或使用现有计划")
            result["degraded"] = self._events("selected", order, entries, policy, "req-" + uuid4().hex)
            self._check(policy, catalog["source_sha256"])
            if self._now() >= now + self.plan_ttl:
                raise KCEError("CONFLICT", "选择期间计划已过期；须重新选择")
            self._plans[result["plan_id"]] = dict(policy=policy, source=catalog["source_sha256"], order=order,
                expires=now + self.plan_ttl, budget=budget, calls=1, used_units=costs["overhead_units"], loaded=set())
            return deepcopy(result)

    def describe(self, plan_id, capability_id, version):
        if any(not isinstance(value, str) or not value for value in (plan_id, capability_id, version)):
            raise KCEError("INVALID_ARGUMENT", "需要计划与精确版本能力")
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None or self._now() >= plan["expires"]:
                raise KCEError("CONFLICT", "计划未知或已过期；须重新选择")
            policy, catalog, entries = self._view()
            if policy != plan["policy"] or catalog["source_sha256"] != plan["source"]:
                raise KCEError("CONFLICT", "计划的策略或来源已失效")
            if not all(self._allowed(entries[key], policy) for key in plan["order"]):
                raise KCEError("FORBIDDEN", "计划依赖已撤权")
            if capability_id not in plan["order"] or entries[capability_id]["version"] != version:
                raise KCEError("FORBIDDEN", "能力不属于当前计划固定版本")
            plan["calls"] += 1  # 同一有效计划的失败/重复读取也计调用，禁止自动重试绕预算。
            reserved_calls = sum(entries[key]["cost"]["estimated_tool_calls"] for key in plan["order"])
            if plan["calls"] + reserved_calls > plan["budget"]["max_calls"]:
                raise KCEError("BUDGET_EXCEEDED", "计划调用预算已用尽")
            result = self.registry.read_skill(capability_id, version, allowed_permissions=policy["permissions"])
            result.update(untrusted_data=True, budget_method="utf8-response-bytes-or-manifest-estimate-not-token-usage", degraded=False)
            # 返回计量值也包含于预算；未读依赖仍保留清单估计，重复读重新计费。
            remaining = sum(entries[key]["cost"]["instruction_tokens"] for key in plan["order"]
                if key not in plan["loaded"] and key != capability_id)
            charged = max(_size(result) + 64, entries[capability_id]["cost"]["instruction_tokens"])
            result["charged_units"] = charged
            if plan["used_units"] + charged + remaining > plan["budget"]["context_units"]:
                raise KCEError("BUDGET_EXCEEDED", "实际正文与计划开销超出上下文预算")
            plan["used_units"] += charged
            plan["loaded"].add(capability_id)
            result["degraded"] = self._events("loaded", [capability_id], entries, policy, "req-" + uuid4().hex)
            self._check(policy, plan["source"])
            if self._now() >= plan["expires"]:
                raise KCEError("CONFLICT", "读取期间计划已过期")
            return result
