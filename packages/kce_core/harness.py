"""固定单域的模型工具白名单；不持有审核入口、任务状态或通用执行器。"""
from copy import deepcopy
from contextlib import nullcontext
import hashlib
import json
import re
from uuid import uuid4

from jsonschema import Draft202012Validator

from .errors import KCEError
from .knowledge import parse_note


def _object(properties, required):
    return dict(type="object", properties=properties, required=required, additionalProperties=False)


STRING = dict(type="string", minLength=1, maxLength=1024)
INTEGER = dict(type="integer", minimum=1, maximum=16000)
TOOL_SCHEMAS = {
    "kb_search": _object(dict(query=STRING, top_k=dict(type="integer", minimum=1, maximum=5), budget_bytes=INTEGER), ["query"]),
    "kb_read": _object(dict(id=STRING, revision=dict(type="integer", minimum=1),
        section=dict(enum=["quick", "detail", "evidence", "full"]), max_bytes=INTEGER), ["id"]),
    "kb_capture": _object(dict(content=dict(type="string", minLength=1, maxLength=1048576)), ["content"]),
    "kb_clue": _object(dict(text=dict(type="string", minLength=1, maxLength=500),
        kind=dict(enum=["decision", "correction", "note"])), ["text"]),
    "cap_discover": _object(dict(task=STRING, limit=dict(type="integer", minimum=1, maximum=20)), ["task"]),
    "cap_compose": _object(dict(task=STRING, budget=_object(dict(
        max_skills=dict(type="integer", minimum=0, maximum=20), max_tools=dict(type="integer", minimum=0, maximum=20),
        context_units=dict(type="integer", minimum=0, maximum=64000), max_calls=dict(type="integer", minimum=0, maximum=64)),
        ["max_skills", "max_tools", "context_units", "max_calls"]),
        candidate_ids=dict(type="array", maxItems=20, uniqueItems=True, items=STRING),
        optional_ids=dict(type="array", maxItems=20, uniqueItems=True, items=STRING),
        requested_mode=dict(enum=["recommendation_only", "native_lazy", "proxy_lazy"])), ["task"]),
    "cap_describe": _object(dict(plan_id=STRING, capability_id=STRING, version=STRING), ["plan_id", "capability_id", "version"]),
}
POLICY_FIELDS = {"version", "domain_id", "harness", "harness_version", "model_provider", "allowed_tools", "access_epoch", "capture_scope"}


class HarnessGateway:
    def __init__(self, router, *, policy_lookup, domain_id, harness, harness_version,
                 model_provider, allowed_model_providers, composer=None, read_scope=None,
                 commit_stamp=None, commit_lock=None):
        self.router, self.composer, self.policy_lookup = router, composer, policy_lookup
        self.identity = dict(domain_id=domain_id, harness=harness, harness_version=harness_version, model_provider=model_provider)
        self.allowed_model_providers = tuple(allowed_model_providers)
        self._read_scope = read_scope or nullcontext
        self._commit_stamp = commit_stamp
        self._commit_lock = commit_lock or nullcontext
        if router.adapter.domain_id != domain_id:
            raise KCEError("FORBIDDEN", "网关与知识域不一致")

    def commit_guard(self):
        """返回提交临界区所需的戳记函数和跨进程协调锁。"""
        def stamp():
            policy = self._policy()
            policy_sha = hashlib.sha256(
                json.dumps(policy, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            authority_stamp = self._commit_stamp() if self._commit_stamp is not None else None
            return (policy_sha, authority_stamp)
        return stamp, self._commit_lock

    def _policy(self):
        try:
            policy = deepcopy(self.policy_lookup())
        except Exception:
            raise KCEError("UNAVAILABLE", "受信接入策略不可用") from None
        optional = {"capability_source_sha256", "capability_policy"}
        if (not isinstance(policy, dict) or set(policy) not in (POLICY_FIELDS, POLICY_FIELDS | optional)
                or type(policy.get("version")) is not int or policy["version"] != 1
                or type(policy.get("access_epoch")) is not int or policy["access_epoch"] < 1
                or policy.get("capture_scope") not in ("personal", "company", "public")
                or any(policy.get(key) != value for key, value in self.identity.items())
                or not isinstance(policy.get("allowed_tools"), list)
                or any(not isinstance(name, str) or name not in TOOL_SCHEMAS for name in policy["allowed_tools"])
                or len(set(policy["allowed_tools"])) != len(policy["allowed_tools"])):
            raise KCEError("FORBIDDEN", "接入策略或固定身份无效")
        provider = self.identity["model_provider"]
        if provider is not None and (not isinstance(provider, str) or provider not in self.allowed_model_providers):
            raise KCEError("FORBIDDEN", "模型出口未获所属域许可")
        for key in ("domain_id", "harness", "harness_version"):
            if not isinstance(policy[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}", policy[key]):
                raise KCEError("FORBIDDEN", "固定身份格式无效")
        if optional <= set(policy):
            cap = policy["capability_policy"]
            if (not isinstance(policy["capability_source_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", policy["capability_source_sha256"])
                    or not isinstance(cap, dict) or any(cap.get(key) != value for key, value in self.identity.items())
                    or cap.get("allowed_model_providers") != list(self.allowed_model_providers)):
                raise KCEError("FORBIDDEN", "能力策略与接入身份不一致")
        return policy

    def tools(self):
        policy = self._policy()
        return {name: deepcopy(schema) for name, schema in TOOL_SCHEMAS.items() if name in policy["allowed_tools"]}

    def prepare_observatory(self):
        """服务接受请求前校验既有观测；丢弃heat结果，不初始化或清理。"""
        if self.router.heat is not None:
            try:
                self.router.heat.snapshot(as_of=self.router.clock())
            except KCEError as error:
                if error.code == "FORBIDDEN":
                    raise
            except Exception:
                pass  # 观测故障沿用请求内降级；知识批准不能因此放宽。

    def _check_knowledge(self, hits):
        # 策略回调也可能触发撤权；在最后回调后检查完整批准和实际文件。
        adapter = self.router.adapter
        for hit in hits:
            grant = adapter._grant(hit["id"])
            if (grant.revision, grant.sha256, grant.access_epoch) != (hit["revision"], hit["checksum"], hit["access_epoch"]):
                raise KCEError("CONFLICT", "返回前知识批准已变化")
            adapter._authority(grant)

    async def call(self, name, arguments):
        try:
            with (self._read_scope() if name in ("kb_search", "kb_read") else nullcontext()) as check_paths:
                return await self._call(name, arguments, check_paths=check_paths)
        except Exception as error:
            code = error.code if isinstance(error, KCEError) else "UNAVAILABLE"
            return dict(request_id="req-" + uuid4().hex, ok=False, error=dict(code=code,
                message="受信读取检查失败"), untrusted_data=True)

    async def _call(self, name, arguments, *, check_paths=None):
        request = "req-" + uuid4().hex
        try:
            if not isinstance(name, str) or name not in TOOL_SCHEMAS:
                raise KCEError("UNSUPPORTED", "工具未支持")
            policy = self._policy()
            if name not in policy["allowed_tools"]:
                raise KCEError("FORBIDDEN", "工具未获许可")
            try:
                arguments = json.loads(json.dumps(arguments, ensure_ascii=True, allow_nan=False))
                size = len(json.dumps(arguments, ensure_ascii=False).encode("utf-8"))
            except (TypeError, ValueError, UnicodeError, RecursionError):
                raise KCEError("INVALID_ARGUMENT", "工具参数无效") from None
            if size > 1100000 or not Draft202012Validator(TOOL_SCHEMAS[name]).is_valid(arguments):
                raise KCEError("INVALID_ARGUMENT", "工具参数无效或超限")
            if name == "kb_search":
                data = await self.router.search(arguments["query"], top_k=arguments.get("top_k", 5),
                    budget_tokens=arguments.get("budget_bytes", 1500))
            elif name == "kb_read":
                data = await self.router.read(arguments["id"], section=arguments.get("section", "quick"),
                    revision=arguments.get("revision"), max_tokens=arguments.get("max_bytes", 1500))
            elif name == "kb_capture":
                metadata, _ = parse_note(arguments["content"])
                if metadata.get("scope") != policy["capture_scope"]:
                    raise KCEError("FORBIDDEN", "草稿归属与固定接入策略不一致")
                data = await self.router.adapter.create_draft("inbox/capture-" + uuid4().hex + ".md", arguments["content"])
            elif name == "kb_clue":
                from .personal_governance import append_personal_clue
                data = append_personal_clue(
                    self.router.adapter.root,
                    self.identity["domain_id"],
                    arguments["text"],
                    kind=arguments.get("kind", "note"),
                    source=self.identity["harness"],
                    clock=self.router.clock,
                )
            else:
                if self.composer is None:
                    raise KCEError("UNSUPPORTED", "能力目录未配置")
                if name == "cap_discover":
                    data = self.composer.discover(arguments["task"], limit=arguments.get("limit", 10))
                elif name == "cap_compose":
                    data = self.composer.compose(**arguments)
                else:
                    data = self.composer.describe(**arguments)
            if self._policy() != policy:
                raise KCEError("CONFLICT", "操作期间接入策略变化；写入状态须人工核查，不自动重试")
            if name.startswith("cap_") and self.composer is not None:
                self.composer._check(policy["capability_policy"], policy["capability_source_sha256"])
                # Composer 后置回调也须受整份网关撤权约束，而非只检查能力子策略。
                if self._policy() != policy:
                    raise KCEError("CONFLICT", "返回前接入策略变化")
                if self.composer.registry.catalog()["source_sha256"] != policy["capability_source_sha256"]:
                    raise KCEError("CONFLICT", "返回前能力快照变化")
            if name in ("kb_read", "kb_search") and check_paths is not None:
                check_paths()
            if name == "kb_read":
                self._check_knowledge([data])
            elif name == "kb_search":
                self._check_knowledge(data["hits"])
            result = dict(request_id=request, ok=True, data=data, untrusted_data=True,
                work_ref=None, work_state="not_managed_by_kce")
            if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 96000:
                raise KCEError("BUDGET_EXCEEDED", "工具输出超限，未返回正文")
            return result
        except KCEError as error:
            # 不输出下层错误文字，避免第三方异常/参数/路径泄漏。
            code = error.code
        except Exception:
            code = "UNAVAILABLE"
        return dict(request_id=request, ok=False, error=dict(code=code, message="请求未完成；不自动重试写入"), untrusted_data=True)


def load_gateway(config, *, use_derived_fts=False, governance_mode="strict"):
    """仅受信 launcher 调用；config/源/策略/父目录必须由部署者保护。"""
    from pathlib import Path
    from .deployment import load_deployment
    from .publication.io import checked, commit_lock, strict_json
    from .publication.authority import PublicationAuthority
    from .adapters.basic_memory_cli import BasicMemoryCLI
    from .derived_fts import DerivedFTSIndex
    from .knowledge import KnowledgeAdapter
    from .wiki import WikiService
    from .router import KnowledgeRouter
    from .capabilities import build_registry
    from .composer import CapabilityComposer
    from .observatory.store import EventStore, EventCollector
    from .observatory.heat import HeatService

    config = Path(config)
    if not config.is_absolute():
        raise KCEError("FORBIDDEN", "部署配置必须为受信绝对路径")
    deployment = load_deployment(checked(config.parent, config.name))
    policy_name = config.stem + ".harness.json"
    policy_path = checked(deployment.base, policy_name)
    initial = strict_json(policy_path)
    authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)
    backend = BasicMemoryCLI(deployment.knowledge_root, deployment.runtime_root / "bm")
    adapter = KnowledgeAdapter(deployment.knowledge_root, deployment.domain_id, backend, authority.lookup)
    derived_fts = (
        DerivedFTSIndex(deployment.runtime_root / "derived_fts.sqlite3", deployment.domain_id, auto_sync=True)
        if use_derived_fts
        else None
    )
    router = KnowledgeRouter(
        WikiService(adapter),
        derived_fts=derived_fts,
        authority=authority,
        governance_mode=governance_mode,
    )
    gateway = HarnessGateway(router, policy_lookup=lambda: strict_json(
        checked(deployment.base, policy_name)), domain_id=deployment.domain_id,
        harness=initial.get("harness"), harness_version=initial.get("harness_version"),
        model_provider=initial.get("model_provider"), allowed_model_providers=deployment.allowed_model_providers,
        read_scope=authority.read_scope, commit_stamp=authority.commit_stamp,
        commit_lock=lambda: commit_lock(authority.root, required=False))
    policy = gateway._policy()
    collector = None
    try:
        store = EventStore(deployment.runtime_root, deployment.domain_id)
    except KCEError as error:
        if error.code == "FORBIDDEN":
            raise  # 错域/链接不是可用性故障，不能接入另一个域的事件。
        # 不初始化、迁移或修复事件库；缺失/不可用仅观测降级。
    else:
        collector = EventCollector(store)
        adapter.event_collector = collector
        gateway.router.collector = collector
        gateway.router.heat = HeatService(store, deployment.domain_id)
    if "capability_source_sha256" in policy:
        registry = build_registry(deployment.capability_root, domain_id=deployment.domain_id,
            expected_snapshot=policy["capability_source_sha256"])
        gateway.composer = CapabilityComposer(registry, policy_lookup=lambda: gateway._policy()["capability_policy"], collector=collector)
        gateway.composer._policy()
    return gateway
