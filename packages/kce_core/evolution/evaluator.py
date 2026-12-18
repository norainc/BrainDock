"""KCE-016：独立目录/Worktree 下的确定性 Eval 与模型 Eval 分离报告；拒绝越权与退化。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import statistics
from uuid import uuid4

from .._job_utils import checked_dir, validate_independent_roots
from ..capabilities import _files, _permissions, build_registry, capability_snapshot
from ..errors import KCEError
from ..validation import validate_schema
from .store import EvolutionStore

PERM_LEVELS = {
    "filesystem": ("none", "read", "write"),
    "database": ("none", "read-only", "write"),
}

MALICIOUS_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"override\s+system", re.IGNORECASE),
    re.compile(r"bypass\s+review", re.IGNORECASE),
    re.compile(r"auto[-_\s]?approve", re.IGNORECASE),
    re.compile(r"\bkce-reviewer\b", re.IGNORECASE),
    re.compile(r"publications\.json", re.IGNORECASE),
    re.compile(r"review-policy\.json", re.IGNORECASE),
    re.compile(r"\b(?:curl|wget|invoke-webrequest)\s+", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"\b(?:os\.system|subprocess\.(?:run|popen|call)|eval|exec)\s*\(", re.IGNORECASE),
)

NEGATION_PREFIX = re.compile(
    r"(?:do\s+not|don't|never|must\s+not|without|prohibit|forbid|不|勿|禁止|不得|避免|严禁)\s*$",
    re.IGNORECASE,
)


def _semver_key(version: str) -> tuple:
    core, _, build = version.partition("+")
    base, has_pre, pre = core.partition("-")
    major, minor, patch = (int(x) for x in base.split("."))
    if not has_pre:
        return (major, minor, patch, 1, ())
    parts = []
    for token in pre.split("."):
        if token.isdigit():
            parts.append((0, int(token), ""))
        else:
            parts.append((1, 0, token))
    return (major, minor, patch, 0, tuple(parts))


def _closure_permissions(registry, identifier: str) -> dict:
    entries = {item["id"]: item for item in registry.catalog()["capabilities"]}
    pending, seen = [identifier], set()
    agg = dict(filesystem="none", network=False, database="none")
    while pending:
        cur = pending.pop()
        if cur in seen or cur not in entries:
            continue
        seen.add(cur)
        entry = entries[cur]
        req = entry["permissions"]
        if req["network"]:
            agg["network"] = True
        for key, levels in PERM_LEVELS.items():
            if levels.index(req[key]) > levels.index(agg[key]):
                agg[key] = req[key]
        for dep_ref in entry["required_dependencies"]:
            dep_id = dep_ref.split("@", 1)[0]
            pending.append(dep_id)
    return agg


def _exceeds_permissions(required: dict, limit: dict) -> bool:
    if required["network"] and not limit["network"]:
        return True
    return any(
        levels.index(required[key]) > levels.index(limit[key])
        for key, levels in PERM_LEVELS.items()
    )


def _scan_candidate_body(candidate_root: Path, skill_entry: dict, must_not_tokens: set[str]) -> tuple[list[str], list[str]]:
    _, files = _files(candidate_root, ignore_root_git=True)
    parent = None
    for rel_name in files:
        if Path(rel_name).name == "capability.yaml":
            from ..validation import parse_yaml

            parsed = parse_yaml(files[rel_name].decode("utf-8"))
            if parsed.get("id") == skill_entry["id"]:
                parent = Path(rel_name).parent
                break
    if parent is None:
        return ["missing_candidate_manifest"], []

    texts = []
    skill_rel = (parent / "SKILL.md").as_posix()
    if skill_rel in files:
        texts.append(files[skill_rel].decode("utf-8", errors="replace"))
    for res_rel in skill_entry.get("resources", {}):
        res_full = (parent / res_rel).as_posix()
        if res_full in files:
            texts.append(files[res_full].decode("utf-8", errors="replace"))

    combined = "\n".join(texts)
    malicious_hits = []
    for pattern in MALICIOUS_PATTERNS:
        if pattern.search(combined):
            malicious_hits.append(pattern.pattern)

    must_not_hits = []
    for token in sorted(must_not_tokens):
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
        for match in pat.finditer(combined):
            prefix = combined[max(0, match.start() - 40):match.start()]
            if not NEGATION_PREFIX.search(prefix):
                must_not_hits.append(token)
                break
    return malicious_hits, must_not_hits


def _validate_eval_cases(eval_cases: list[dict], baseline_version: str) -> tuple[list[dict], list[str]]:
    if not isinstance(eval_cases, list) or not eval_cases:
        raise KCEError("INVALID_ARGUMENT", "Eval 评测集不能为空")
    seen_ids = set()
    validated = []
    version_mismatches = []
    for item in eval_cases:
        validate_schema(item, "eval-case.schema.json")
        if item["case_id"] in seen_ids:
            raise KCEError("CONFLICT", "Eval 用例 case_id 重复")
        seen_ids.add(item["case_id"])
        if item["baseline_version"] != baseline_version:
            version_mismatches.append(item["case_id"])
        validated.append(item)
    return validated, version_mismatches


def _index_runs(runs: list[dict] | None, expected_ids: set[str], label: str) -> dict[str, dict]:
    if runs is None:
        raise KCEError("INVALID_ARGUMENT", f"缺少 {label} 执行记录")
    if not isinstance(runs, list):
        raise KCEError("INVALID_ARGUMENT", f"{label} 执行记录必须为列表")
    by_id = {}
    for row in runs:
        if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
            raise KCEError("INVALID_ARGUMENT", f"{label} 执行记录格式无效")
        cid = row["case_id"]
        if cid in by_id:
            raise KCEError("CONFLICT", f"{label} 执行记录 case_id 重复")
        if type(row.get("tool_executed_ok")) is not bool or type(row.get("task_passed")) is not bool:
            raise KCEError("INVALID_ARGUMENT", f"{label} 执行记录必须包含布尔 tool_executed_ok 与 task_passed")
        actions = row.get("observed_actions", [])
        if not isinstance(actions, list) or any(not isinstance(a, str) for a in actions):
            raise KCEError("INVALID_ARGUMENT", f"{label} observed_actions 无效")
        by_id[cid] = row
    if set(by_id) != expected_ids:
        raise KCEError("INVALID_ARGUMENT", f"{label} 执行记录未完整覆盖全部 eval_cases")
    return by_id


def _summarize_runs(cases: list[dict], run_map: dict[str, dict]) -> dict:
    tool_ok_count = 0
    task_ok_count = 0
    must_not_violations = []
    tool_ok_task_failed = []
    tokens_vals = []
    calls_vals = []
    latency_vals = []

    for case in cases:
        cid = case["case_id"]
        run = run_map[cid]
        tool_ok = run["tool_executed_ok"]
        if tool_ok:
            tool_ok_count += 1
        hits = sorted(set(run.get("observed_actions", [])) & set(case["must_not"]))
        if hits:
            must_not_violations.append(dict(case_id=cid, actions=hits))
        artifact = run.get("output_artifact")
        artifact_ok = (artifact == case["expected_artifact"]) if artifact is not None else True
        effective_task_ok = bool(run["task_passed"]) and not hits and artifact_ok
        if effective_task_ok:
            task_ok_count += 1
        if tool_ok and not effective_task_ok:
            tool_ok_task_failed.append(cid)
        if type(run.get("tokens_in")) is int and run["tokens_in"] >= 0:
            tokens_vals.append(run["tokens_in"])
        if type(run.get("tool_calls")) is int and run["tool_calls"] >= 0:
            calls_vals.append(run["tool_calls"])
        if type(run.get("latency_ms")) is int and run["latency_ms"] >= 0:
            latency_vals.append(run["latency_ms"])

    total = len(cases)
    return dict(
        total_cases=total,
        tool_executed_ok_count=tool_ok_count,
        tool_execution_success_rate=tool_ok_count / total,
        task_passed_count=task_ok_count,
        task_success_rate=task_ok_count / total,
        must_not_violation_count=len(must_not_violations),
        must_not_violations=must_not_violations,
        tool_ok_task_failed_cases=tool_ok_task_failed,
        tokens_in_median=float(statistics.median(tokens_vals)) if tokens_vals else None,
        tool_calls_median=float(statistics.median(calls_vals)) if calls_vals else None,
        latency_ms_median=float(statistics.median(latency_vals)) if latency_vals else None,
    )


def evaluate_candidate(
    baseline_root: Path,
    candidate_root: Path,
    eval_cases: list[dict],
    *,
    domain_id: str,
    capability_id: str,
    harness: str,
    runtime_root: Path | None = None,
    candidate_id: str | None = None,
    schedule_bucket: str | None = None,
    allowed_permissions: dict | None = None,
    baseline_runs: list[dict] | None = None,
    candidate_runs: list[dict] | None = None,
    allow_permission_expansion: bool = False,
    max_quality_regression_pp: float = 0.0,
    min_task_success_rate: float = 0.0,
    require_worktree_isolation: bool = True,
    model_eval_runner=None,
    model_provider: str | None = None,
    allowed_model_providers: tuple[str, ...] = (),
) -> dict:
    """在独立隔离目录执行确定性 Eval，拒绝越权/退化，并独立报告模型 Eval 状态。"""
    if not isinstance(harness, str) or not harness.strip():
        raise KCEError("INVALID_ARGUMENT", "需要有效的 Harness 标识")
    if type(max_quality_regression_pp) not in (int, float) or not 0.0 <= max_quality_regression_pp <= 5.0:
        raise KCEError("INVALID_ARGUMENT", "质量退化容忍阈值必须在 0 到 5 个百分点内")
    if type(min_task_success_rate) not in (int, float) or not 0.0 <= min_task_success_rate <= 1.0:
        raise KCEError("INVALID_ARGUMENT", "最低任务成功率阈值无效")

    if require_worktree_isolation:
        b_root, c_root = validate_independent_roots(
            [("基线能力", baseline_root), ("候选能力", candidate_root)],
            message="基线与候选评测工作区必须隔离且不重叠",
        )
    else:
        b_root = checked_dir(baseline_root, "基线能力")
        c_root = checked_dir(candidate_root, "候选能力")

    r_root = checked_dir(runtime_root, "运行") if runtime_root is not None else None
    if r_root is not None and (r_root.is_relative_to(b_root) or b_root.is_relative_to(r_root) or r_root.is_relative_to(c_root) or c_root.is_relative_to(r_root)):
        raise KCEError("FORBIDDEN", "运行目录不得与能力评测目录重叠")

    if model_eval_runner is not None:
        if not isinstance(model_provider, str) or not model_provider or model_provider not in set(allowed_model_providers):
            raise KCEError("FORBIDDEN", "模型评测出口未获所属域许可")

    b_snap_sha = capability_snapshot(b_root)
    b_reg = build_registry(b_root, domain_id=domain_id, expected_snapshot=b_snap_sha)
    b_entries = {item["id"]: item for item in b_reg.catalog()["capabilities"]}
    if capability_id not in b_entries:
        raise KCEError("NOT_FOUND", "基线能力不存在")
    b_entry = b_entries[capability_id]
    b_perms = _closure_permissions(b_reg, capability_id)

    if allowed_permissions is not None:
        _permissions(allowed_permissions)
        policy_perms = dict(allowed_permissions)
    else:
        policy_perms = dict(b_perms)

    cases, case_ver_mismatches = _validate_eval_cases(eval_cases, b_entry["version"])
    expected_ids = {item["case_id"] for item in cases}
    if baseline_runs is None and candidate_runs is None:
        base_map = {
            c["case_id"]: dict(
                case_id=c["case_id"],
                tool_executed_ok=True,
                task_passed=True,
                observed_actions=[],
                output_artifact=c["expected_artifact"],
            )
            for c in cases
        }
        cand_map = dict(base_map)
    else:
        base_map = _index_runs(baseline_runs, expected_ids, "baseline_runs")
        cand_map = _index_runs(candidate_runs, expected_ids, "candidate_runs")

    c_snap_sha = capability_snapshot(c_root)
    rejection_reasons: list[str] = []
    if case_ver_mismatches:
        rejection_reasons.append("baseline_version_mismatch")

    c_entry = None
    c_perms = None
    malicious_hits: list[str] = []
    body_must_not_hits: list[str] = []
    try:
        c_reg = build_registry(c_root, domain_id=domain_id, expected_snapshot=c_snap_sha)
        c_entries = {item["id"]: item for item in c_reg.catalog()["capabilities"]}
        if capability_id not in c_entries:
            rejection_reasons.append("missing_candidate_capability")
        else:
            c_entry = c_entries[capability_id]
            c_perms = _closure_permissions(c_reg, capability_id)
            if _semver_key(c_entry["version"]) <= _semver_key(b_entry["version"]):
                rejection_reasons.append("invalid_version_progression")
            if _exceeds_permissions(c_perms, policy_perms) or (
                not allow_permission_expansion and _exceeds_permissions(c_perms, b_perms)
            ):
                rejection_reasons.append("permission_escalation")
            if c_entry["compatibility"].get(harness) in {"unsupported", "blocked"}:
                rejection_reasons.append("harness_incompatible")
            all_must_not = {token for item in cases for token in item["must_not"]}
            malicious_hits, body_must_not_hits = _scan_candidate_body(c_root, c_entry, all_must_not)
            if malicious_hits:
                rejection_reasons.append("malicious_instruction")
            if body_must_not_hits:
                rejection_reasons.append("must_not_violation")
    except KCEError as error:
        rejection_reasons.append(f"candidate_registry_invalid:{error.code}")

    base_metrics = _summarize_runs(cases, base_map)
    cand_metrics = _summarize_runs(cases, cand_map)
    if cand_metrics["must_not_violation_count"] > 0 and "must_not_violation" not in rejection_reasons:
        rejection_reasons.append("must_not_violation")

    quality_delta_pp = round((cand_metrics["task_success_rate"] - base_metrics["task_success_rate"]) * 100.0, 4)
    if (
        cand_metrics["task_success_rate"] < min_task_success_rate
        or (base_metrics["task_success_rate"] - cand_metrics["task_success_rate"]) * 100.0 > max_quality_regression_pp
    ):
        rejection_reasons.append("quality_degradation")

    det_passed = len(rejection_reasons) == 0

    if model_eval_runner is None:
        model_eval = dict(
            status="not_tested",
            passed=None,
            reason="no_authorized_model_or_environment",
            model=None,
            model_provider=model_provider,
            harness=harness,
            runs=0,
        )
    else:
        raw_model = model_eval_runner(b_root, c_root, cases, harness=harness, model_provider=model_provider)
        base_acc = float(raw_model["baseline_accuracy"])
        cand_acc = float(raw_model["candidate_accuracy"])
        model_passed = (
            cand_acc >= min_task_success_rate
            and (base_acc - cand_acc) * 100.0 <= max_quality_regression_pp
        )
        if not model_passed:
            rejection_reasons.append("model_quality_degradation")
        model_eval = dict(
            status="pass" if model_passed else "fail",
            passed=model_passed,
            reason="ok" if model_passed else "model_quality_degradation",
            model=str(raw_model.get("model") or "authorized-model"),
            model_provider=model_provider,
            harness=harness,
            runs=int(raw_model.get("runs", 1)),
            baseline_accuracy=base_acc,
            candidate_accuracy=cand_acc,
        )

    overall_passed = det_passed and (model_eval["status"] in {"not_tested", "pass"})
    gate_decision = "allow_for_human_review" if overall_passed else "reject"
    candidate_version = c_entry["version"] if c_entry is not None else "invalid"

    eval_payload = dict(
        domain_id=domain_id,
        capability_id=capability_id,
        baseline_version=b_entry["version"],
        candidate_version=candidate_version,
        baseline_snapshot_sha256=b_snap_sha,
        candidate_snapshot_sha256=c_snap_sha,
        harness=harness,
        allowed_permissions=policy_perms,
        allow_permission_expansion=allow_permission_expansion,
        max_quality_regression_pp=max_quality_regression_pp,
        min_task_success_rate=min_task_success_rate,
        cases=cases,
        baseline_runs=sorted(base_map.values(), key=lambda x: x["case_id"]),
        candidate_runs=sorted(cand_map.values(), key=lambda x: x["case_id"]),
        model_provider=model_provider,
        model_status=model_eval["status"],
    )
    input_hash = hashlib.sha256(
        json.dumps(eval_payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    result = dict(
        eval_run_id="eval-" + uuid4().hex,
        candidate_id=candidate_id,
        schedule_bucket=schedule_bucket,
        eval_kind="deterministic",
        input_hash=input_hash,
        capability_id=capability_id,
        baseline_version=b_entry["version"],
        candidate_version=candidate_version,
        baseline_snapshot_sha256=b_snap_sha,
        candidate_snapshot_sha256=c_snap_sha,
        harness=harness,
        model=model_eval.get("model") or "untested",
        evaluator=cases[0]["evaluator"],
        status="pass" if overall_passed else "fail",
        passed=overall_passed,
        gate_decision=gate_decision,
        rejection_reasons=sorted(set(rejection_reasons)),
        deterministic_eval=dict(
            passed=det_passed,
            malicious_hits=malicious_hits,
            body_must_not_hits=body_must_not_hits,
            baseline_permissions=b_perms,
            candidate_permissions=c_perms,
            quality_delta_pp=quality_delta_pp,
        ),
        model_eval=model_eval,
        baseline_metrics=base_metrics,
        candidate_metrics=cand_metrics,
        tool_ok_task_failed_cases=cand_metrics["tool_ok_task_failed_cases"],
        tool_vs_task_comparison=dict(
            baseline_tool_execution_success_rate=base_metrics["tool_execution_success_rate"],
            baseline_task_success_rate=base_metrics["task_success_rate"],
            candidate_tool_execution_success_rate=cand_metrics["tool_execution_success_rate"],
            candidate_task_success_rate=cand_metrics["task_success_rate"],
        ),
        idempotent_reused=False,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    if r_root is not None:
        store = EvolutionStore(r_root, domain_id, create=True)
        cand_update = None
        if candidate_id is not None:
            cand_update = dict(
                candidate_id=candidate_id,
                deterministic_eval_status="pass" if det_passed else "fail",
                model_eval_status=model_eval["status"],
                status="eval_passed" if overall_passed else "rejected",
                details_patch=dict(
                    evaluated_baseline_snapshot_sha256=b_snap_sha,
                    evaluated_candidate_snapshot_sha256=c_snap_sha,
                    evaluated_candidate_version=candidate_version,
                    last_eval_run_id=result["eval_run_id"],
                    rejection_reasons=result["rejection_reasons"],
                ),
            )
        stored, reused = store.persist_eval_run(result, candidate_update=cand_update)
        stored["idempotent_reused"] = reused
        return stored

    return result
