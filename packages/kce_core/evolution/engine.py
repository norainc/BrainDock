"""KCE-016：Skill Evolution 周报聚合、异常检测与候选版本生成；不自动修改或发布。"""
from collections import defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
from uuid import uuid4

from .._job_utils import (
    checked_subpath,
    git_diff_entries,
    inspect_git_root,
    parse_as_of_and_week,
    validate_independent_roots,
    week_utc_bounds,
    write_temp_file,
)
from ..capabilities import DEPENDENCY, _files, _snapshot
from ..errors import KCEError
from ..knowledge import parse_note, read_note_bytes, safe_note_path
from ..observatory.store import EventStore
from ..publication.authority import NOTE_LIMIT, PublicationAuthority
from ..publication.io import checked
from ..validation import parse_yaml, validate_knowledge, validate_schema
from .store import EvolutionStore, candidate_key
from .._compat import is_junction

TASK_TYPE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
RARE_NECESSARY_HINTS = ("review", "recovery", "backup", "security", "audit", "governance", "rollback")


def _authority_stamp(authority: PublicationAuthority):
    return authority.commit_stamp()


def _bump_semver(version: str, part: str = "patch") -> str:
    core, _, _ = version.partition("+")
    base, _, _ = core.partition("-")
    major, minor, patch = (int(item) for item in base.split("."))
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def _nearest_rank_p95(values: list[int | float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return float(ordered[math.ceil(len(ordered) * 0.95) - 1])


def _distribution_stats(values: list[int | float], missing_samples: int) -> dict:
    if not values:
        return dict(
            known_samples=0,
            missing_samples=missing_samples,
            min=None,
            median=None,
            p95=None,
            max=None,
            spread=None,
        )
    ordered = sorted(values)
    med = float(statistics.median(ordered))
    p95 = _nearest_rank_p95(ordered)
    return dict(
        known_samples=len(ordered),
        missing_samples=missing_samples,
        min=float(ordered[0]),
        median=med,
        p95=p95,
        max=float(ordered[-1]),
        spread=round(float(p95 - med), 4) if p95 is not None else None,
    )


def _scan_capabilities(capability_root: Path) -> dict:
    root, files = _files(capability_root, ignore_root_git=True)
    snapshot_sha = _snapshot(files)
    entries: dict[str, dict] = {}

    for rel_name, data in sorted(files.items()):
        if Path(rel_name).name != "capability.yaml":
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            raise KCEError("INVALID_ARGUMENT", "能力清单必须为 UTF-8") from None
        manifest = parse_yaml(text)
        validate_schema(manifest, "capability.schema.json")
        identifier = manifest["id"]
        if identifier in entries:
            raise KCEError("CONFLICT", "能力 ID 重复")
        parent = Path(rel_name).parent
        body_rel = (parent / ("SKILL.md" if manifest["kind"] == "skill" else f"{manifest['kind'].upper()}.md")).as_posix()
        body_bytes = files.get(body_rel)
        body_lines = len(body_bytes.decode("utf-8", errors="replace").splitlines()) if body_bytes is not None else 0
        body_sha = hashlib.sha256(body_bytes).hexdigest() if body_bytes is not None else None
        entries[identifier] = dict(
            manifest=manifest,
            rel_path=rel_name,
            body_rel=body_rel if body_bytes is not None else None,
            body_lines=body_lines,
            body_bytes=len(body_bytes) if body_bytes is not None else 0,
            body_sha256=body_sha,
        )

    if not entries:
        raise KCEError("INVALID_ARGUMENT", "能力目录为空")
    return dict(snapshot_sha256=snapshot_sha, entries=entries)


def _load_knowledge_status(knowledge_root: Path | None, domain_id: str) -> dict:
    if knowledge_root is None:
        return dict(authority=None, start_stamp=None, snapshot_sha256=None, kb_status={})
    control_dir = checked(knowledge_root, ".knowledge")
    policy_path = checked(knowledge_root, ".knowledge/review-policy.json")
    state_path = checked(knowledge_root, ".knowledge/publications.json")
    authority = None
    start_stamp = None
    records = {}
    digest_pairs = []
    if policy_path.exists() or state_path.exists() or (control_dir.exists() and any(control_dir.iterdir())):
        authority = PublicationAuthority(knowledge_root, domain_id)
        start_stamp = _authority_stamp(authority)
        records = dict(authority._state()["records"])
        digest_pairs.append((".knowledge/publications.json", start_stamp[2]))

    kb_status: dict[str, dict] = {}

    def _refuse(err):
        raise err

    for directory, dirs, files in os.walk(knowledge_root, followlinks=False, onerror=_refuse):
        for name in dirs + files:
            child = Path(directory) / name
            if child.is_symlink() or is_junction(child):
                raise KCEError("FORBIDDEN", "知识目录不允许链接")
        dirs[:] = sorted(name for name in dirs if name not in {".git", ".obsidian", ".knowledge", "inbox"})
        for name in sorted(files):
            if not name.lower().endswith(".md"):
                continue
            path = Path(directory) / name
            relative = path.relative_to(knowledge_root).as_posix()
            safe_note_path(knowledge_root, relative)
            raw = read_note_bytes(path, NOTE_LIMIT)
            raw_sha = hashlib.sha256(raw).hexdigest()
            digest_pairs.append((relative, raw_sha))
            meta, _ = parse_note(raw.decode("utf-8"))
            canonical = validate_knowledge(meta)
            rec = records.get(canonical["id"])
            kb_status[canonical["id"]] = dict(
                exists=True,
                status=canonical["status"],
                authority_state=rec["state"] if rec is not None else ("unregistered" if authority is not None else "markdown_only"),
                revision=canonical["revision"],
                review_after=canonical.get("review_after"),
                sha256=raw_sha,
            )

    for identifier, rec in records.items():
        if identifier not in kb_status:
            kb_status[identifier] = dict(
                exists=False,
                status=rec["state"],
                authority_state=rec["state"],
                revision=rec["revision"],
                review_after=None,
                sha256=rec["sha256"],
            )

    snap_sha = hashlib.sha256(
        json.dumps(sorted(digest_pairs), ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return dict(authority=authority, start_stamp=start_stamp, snapshot_sha256=snap_sha, kb_status=kb_status)


def _read_observatory(runtime_root: Path, domain_id: str, schedule_bucket: str, observatory_store) -> tuple[list[dict], str, str]:
    start_iso, end_iso = week_utc_bounds(schedule_bucket)
    store = observatory_store
    if store is not None:
        if getattr(store, "domain_id", None) != domain_id:
            raise KCEError("FORBIDDEN", "观测事件库不属于当前域")
    else:
        obs_path = checked_subpath(runtime_root, "observatory.sqlite3", "演进路径不允许链接")
        if not obs_path.exists():
            return [], "missing", "0" * 64
        try:
            store = EventStore(runtime_root, domain_id, create=False)
        except KCEError as error:
            if error.code == "FORBIDDEN":
                raise
            return [], "unavailable", "0" * 64
    try:
        events = store.read_events(start_iso, end_iso)
    except KCEError as error:
        if error.code == "FORBIDDEN":
            raise
        return [], "unavailable", "0" * 64

    fingerprint_rows = [
        [
            ev["event_id"],
            ev["request_id"],
            ev["harness"],
            ev["event_type"],
            ev["asset_kind"],
            ev["asset_id"],
            ev["revision"],
            ev["occurred_at"],
            ev["evidence_kind"],
            ev["result_code"],
            ev["latency_ms"],
            ev["tokens_in"],
            ev["tokens_out"],
        ]
        for ev in events
    ]
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_rows, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return events, "ok", fingerprint


def _validate_request_task_types(mapping: dict[str, str] | None) -> dict[str, str]:
    if mapping is None:
        return {}
    if not isinstance(mapping, dict):
        raise KCEError("INVALID_ARGUMENT", "task_type 映射必须为对象")
    cleaned = {}
    for req_id, task_type in mapping.items():
        if not isinstance(req_id, str) or not req_id.strip() or not isinstance(task_type, str) or not TASK_TYPE_PATTERN.fullmatch(task_type):
            raise KCEError("INVALID_ARGUMENT", "task_type 仅允许安全短标识")
        cleaned[req_id] = task_type
    return cleaned


def _aggregate_groups(
    events: list[dict],
    request_task_types: dict[str, str],
    min_samples: int,
) -> list[dict]:
    req_evals: dict[str, list[dict]] = defaultdict(list)
    req_cap_events: dict[tuple[str, str, str, str], list[dict]] = defaultdict(list)

    for ev in events:
        if ev["event_type"] == "task.evaluated":
            req_evals[ev["request_id"]].append(ev)
        elif ev["asset_kind"] == "capability" and ev["asset_id"] and ev["revision"]:
            key = (ev["request_id"], ev["asset_id"], ev["revision"], ev["harness"])
            req_cap_events[key].append(ev)

    grouped: dict[tuple[str, str, str, str], dict] = {}

    for (req_id, cap_id, version, harness), cap_evs in sorted(req_cap_events.items()):
        task_type = request_task_types.get(req_id, "unknown")
        gkey = (cap_id, version, harness, task_type)
        bucket = grouped.setdefault(
            gkey,
            dict(
                capability_id=cap_id,
                version=version,
                harness=harness,
                task_type=task_type,
                requests=set(),
                valid_requests=set(),
                discovered_count=0,
                selected_count=0,
                loaded_count=0,
                invoked_count=0,
                completed_count=0,
                completed_ok_count=0,
                completed_failed_count=0,
                completed_unknown_count=0,
                task_ok_count=0,
                task_failed_count=0,
                task_conflicting_count=0,
                task_unknown_count=0,
                task_self_report_count=0,
                tokens_values=[],
                tokens_missing=0,
                calls_values=[],
                calls_missing=0,
                latency_values=[],
                latency_missing=0,
                task_type_missing=False,
            ),
        )
        bucket["requests"].add(req_id)
        if task_type == "unknown":
            bucket["task_type_missing"] = True

        req_invoked = 0
        req_completed = 0
        req_tokens = []
        req_latency = []
        for ev in cap_evs:
            etype = ev["event_type"]
            rc = ev["result_code"]
            if etype == "capability.discovered":
                bucket["discovered_count"] += 1
            elif etype == "capability.selected":
                bucket["selected_count"] += 1
            elif etype == "capability.loaded":
                bucket["loaded_count"] += 1
            elif etype == "capability.invoked":
                bucket["invoked_count"] += 1
                req_invoked += 1
            elif etype == "capability.completed":
                bucket["completed_count"] += 1
                req_completed += 1
                if rc == "ok":
                    bucket["completed_ok_count"] += 1
                elif rc == "unknown":
                    bucket["completed_unknown_count"] += 1
                else:
                    bucket["completed_failed_count"] += 1
            if ev["tokens_in"] is not None:
                req_tokens.append(ev["tokens_in"])
            if ev["latency_ms"] is not None:
                req_latency.append(ev["latency_ms"])

        if req_tokens:
            bucket["tokens_values"].append(sum(req_tokens))
        else:
            bucket["tokens_missing"] += 1
        if req_invoked > 0 or req_completed > 0:
            bucket["calls_values"].append(req_invoked)
        else:
            bucket["calls_missing"] += 1
        if req_latency:
            bucket["latency_values"].append(sum(req_latency))
        else:
            bucket["latency_missing"] += 1

        explicit_outcomes = set()
        saw_self_report = False
        saw_unknown = False
        for tev in req_evals.get(req_id, ()):
            if tev["evidence_kind"] == "explicit_eval":
                if tev["result_code"] in {"ok", "failed"}:
                    explicit_outcomes.add(tev["result_code"] == "ok")
                elif tev["result_code"] == "unknown":
                    saw_unknown = True
            elif tev["evidence_kind"] == "self_report":
                saw_self_report = True
            else:
                saw_unknown = True

        if len(explicit_outcomes) == 1:
            bucket["valid_requests"].add(req_id)
            if next(iter(explicit_outcomes)):
                bucket["task_ok_count"] += 1
            else:
                bucket["task_failed_count"] += 1
        elif len(explicit_outcomes) > 1:
            bucket["task_conflicting_count"] += 1
        else:
            if saw_self_report:
                bucket["task_self_report_count"] += 1
            if saw_unknown or not req_evals.get(req_id):
                bucket["task_unknown_count"] += 1

    results = []
    for gkey in sorted(grouped):
        b = grouped[gkey]
        valid_count = len(b["valid_requests"])
        obs_only = valid_count < min_samples
        known_tool = b["completed_ok_count"] + b["completed_failed_count"]
        tool_rate = b["completed_ok_count"] / known_tool if known_tool else None
        eval_count = b["task_ok_count"] + b["task_failed_count"]
        task_rate = b["task_ok_count"] / eval_count if eval_count else None

        tokens_stats = _distribution_stats(b["tokens_values"], b["tokens_missing"])
        calls_stats = _distribution_stats(b["calls_values"], b["calls_missing"])
        latency_stats = _distribution_stats(b["latency_values"], b["latency_missing"])

        missing_dims = []
        if b["task_type_missing"]:
            missing_dims.append("task_type")
        if tokens_stats["known_samples"] == 0:
            missing_dims.append("tokens_in")
        if calls_stats["known_samples"] == 0:
            missing_dims.append("tool_calls")
        if latency_stats["known_samples"] == 0:
            missing_dims.append("latency_ms")
        if eval_count == 0:
            missing_dims.append("task_evaluation")
        if known_tool == 0:
            missing_dims.append("tool_execution")

        spread_parts = []
        if tokens_stats["spread"] is not None:
            spread_parts.append(f"tokens_p95_minus_median={tokens_stats['spread']}")
        if latency_stats["spread"] is not None:
            spread_parts.append(f"latency_p95_minus_median_ms={latency_stats['spread']}")
        distribution_note = (
            ", ".join(spread_parts) if spread_parts else "insufficient_numeric_distribution_samples"
        )

        results.append(
            dict(
                capability_id=b["capability_id"],
                version=b["version"],
                harness=b["harness"],
                task_type=b["task_type"],
                total_requests=len(b["requests"]),
                valid_sample_count=valid_count,
                required_samples=min_samples,
                observation_only=obs_only,
                ranking_eligible=not obs_only,
                tool_execution=dict(
                    discovered_count=b["discovered_count"],
                    selected_count=b["selected_count"],
                    loaded_count=b["loaded_count"],
                    invoked_count=b["invoked_count"],
                    completed_count=b["completed_count"],
                    completed_ok_count=b["completed_ok_count"],
                    completed_failed_count=b["completed_failed_count"],
                    completed_unknown_count=b["completed_unknown_count"],
                    success_rate=tool_rate,
                ),
                task_evaluation=dict(
                    evaluated_count=eval_count,
                    ok_count=b["task_ok_count"],
                    failed_count=b["task_failed_count"],
                    conflicting_count=b["task_conflicting_count"],
                    unknown_count=b["task_unknown_count"],
                    self_report_count=b["task_self_report_count"],
                    success_rate=task_rate,
                ),
                tokens_in=tokens_stats,
                tool_calls=calls_stats,
                latency_ms=latency_stats,
                missing_dimensions=missing_dims,
                distribution_note=distribution_note,
            )
        )
    return results


def _parse_knowledge_ref(reference: str) -> tuple[str, str | None]:
    if "@" in reference and not reference.startswith("@"):
        target, _, ver = reference.rpartition("@")
        if target and ver:
            return target, ver
    return reference, None


def _build_rollback_plan(
    *,
    capability_id: str,
    baseline_version: str,
    capability_snapshot_sha256: str,
    capability_git_head: str | None,
) -> dict:
    return dict(
        capability_id=capability_id,
        restore_version=baseline_version,
        baseline_snapshot_sha256=capability_snapshot_sha256,
        baseline_git_head=capability_git_head,
        steps=[
            "确认失败或回滚原因并保存当前候选现场，不直接覆盖审计历史",
            "恢复已审核旧版本能力源码与经过验证的旧版原生 apm.lock.yaml 字节",
            "执行受控 apm install --no-frozen 与 apm install --frozen，并通过 audit_apm_deployment 核验锁与文件 SHA-256",
            "确认 capability_snapshot 与 baseline_snapshot_sha256 一致，保持旧版本可用",
        ],
    )


def _detect_and_propose(
    *,
    cap_snap: dict,
    kb_snap: dict,
    groups: list[dict],
    baseline_job: dict | None,
    as_of_date: date,
    capability_head: str | None,
    min_samples: int,
    low_success_threshold: float,
    high_tokens_threshold: int,
    high_calls_threshold: float,
    high_latency_threshold_ms: int,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    entries = cap_snap["entries"]
    observations: list[dict] = []
    findings: list[dict] = []
    candidates: list[dict] = []
    comparisons: list[dict] = []

    seen_cap_ids = {grp["capability_id"] for grp in groups if grp["total_requests"] > 0}
    required_targets = set()
    for entry in entries.values():
        for ref in entry["manifest"]["required_dependencies"]:
            dep_id, _ = DEPENDENCY.fullmatch(ref).groups()
            required_targets.add(dep_id)

    # Cross-version / cross-harness distribution comparisons
    by_cap_task: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for grp in groups:
        by_cap_task[(grp["capability_id"], grp["task_type"])].append(grp)
    for (cap_id, task_type), items in sorted(by_cap_task.items()):
        if len(items) > 1:
            comparisons.append(
                dict(
                    capability_id=cap_id,
                    task_type=task_type,
                    variants=[
                        dict(
                            version=item["version"],
                            harness=item["harness"],
                            valid_sample_count=item["valid_sample_count"],
                            observation_only=item["observation_only"],
                            tool_execution_success_rate=item["tool_execution"]["success_rate"],
                            task_success_rate=item["task_evaluation"]["success_rate"],
                            tokens_in_median=item["tokens_in"]["median"],
                            latency_ms_median=item["latency_ms"]["median"],
                        )
                        for item in items
                    ],
                )
            )

    cand_reasons_by_cap: dict[str, list[dict]] = defaultdict(list)
    for grp in groups:
        cap_id = grp["capability_id"]
        if grp["observation_only"]:
            observations.append(
                dict(
                    capability_id=cap_id,
                    version=grp["version"],
                    harness=grp["harness"],
                    task_type=grp["task_type"],
                    valid_sample_count=grp["valid_sample_count"],
                    required_samples=min_samples,
                    observation_only=True,
                    reason="insufficient_valid_samples_for_auto_ranking",
                    tool_execution_success_rate=grp["tool_execution"]["success_rate"],
                    task_success_rate=grp["task_evaluation"]["success_rate"],
                    tokens_in_median=grp["tokens_in"]["median"],
                )
            )
            continue

        task_rate = grp["task_evaluation"]["success_rate"]
        tool_rate = grp["tool_execution"]["success_rate"]
        tok_med = grp["tokens_in"]["median"]
        call_med = grp["tool_calls"]["median"]
        lat_med = grp["latency_ms"]["median"]
        static_tokens = entries[cap_id]["manifest"]["cost"]["instruction_tokens"] if cap_id in entries else 0

        if task_rate is not None and task_rate < low_success_threshold:
            finding = dict(
                kind="low_success_rate",
                severity="high",
                capability_id=cap_id,
                version=grp["version"],
                harness=grp["harness"],
                task_type=grp["task_type"],
                message=f"任务成功率低于阈值 ({task_rate:.2%} < {low_success_threshold:.2%})；工具执行成功率={tool_rate}",
                details=dict(
                    valid_sample_count=grp["valid_sample_count"],
                    task_success_rate=task_rate,
                    tool_execution_success_rate=tool_rate,
                ),
            )
            findings.append(finding)
            cand_reasons_by_cap[cap_id].append(dict(kind="low_success_rate", group=grp))

        overhead_reasons = []
        if tok_med is not None and tok_med > high_tokens_threshold:
            overhead_reasons.append(f"tokens_in_median={tok_med}")
        if static_tokens > high_tokens_threshold:
            overhead_reasons.append(f"instruction_tokens={static_tokens}")
        if call_med is not None and call_med > high_calls_threshold:
            overhead_reasons.append(f"tool_calls_median={call_med}")
        if lat_med is not None and lat_med > high_latency_threshold_ms:
            overhead_reasons.append(f"latency_ms_median={lat_med}")
        if overhead_reasons:
            finding = dict(
                kind="high_overhead",
                severity="medium",
                capability_id=cap_id,
                version=grp["version"],
                harness=grp["harness"],
                task_type=grp["task_type"],
                message="能力上下文/调用/延迟开销偏高",
                details=dict(
                    valid_sample_count=grp["valid_sample_count"],
                    triggers=overhead_reasons,
                    tokens_in_median=tok_med,
                    instruction_tokens=static_tokens,
                    tool_calls_median=call_med,
                    latency_ms_median=lat_med,
                ),
            )
            findings.append(finding)
            cand_reasons_by_cap[cap_id].append(dict(kind="high_overhead", group=grp))

    # Stale knowledge dependencies, unused capabilities, permission changes
    kb_status = kb_snap["kb_status"]
    as_of_iso = as_of_date.isoformat()
    prev_perms = {}
    if baseline_job is not None:
        prev_perms = baseline_job["result"].get("capability_permissions_snapshot", {})

    for cap_id, item in sorted(entries.items()):
        manifest = item["manifest"]
        if kb_snap["snapshot_sha256"] is not None:
            stale_refs = []
            for ref in manifest["knowledge_refs"]:
                target_id, pinned_rev = _parse_knowledge_ref(ref)
                info = kb_status.get(target_id)
                if info is None or not info["exists"]:
                    stale_refs.append(dict(ref=ref, reason="missing_knowledge"))
                elif info["authority_state"] in {"revoked", "deleted", "quarantined", "pending_index"}:
                    stale_refs.append(dict(ref=ref, reason=f"authority_{info['authority_state']}"))
                elif info["status"] in {"deprecated", "archived"}:
                    stale_refs.append(dict(ref=ref, reason=f"status_{info['status']}"))
                elif pinned_rev is not None and str(info["revision"]) != pinned_rev:
                    stale_refs.append(dict(ref=ref, reason="revision_mismatch", expected=pinned_rev, actual=str(info["revision"])))
                elif info.get("review_after") and info["review_after"] < as_of_iso:
                    stale_refs.append(dict(ref=ref, reason="expired_review_date", review_after=info["review_after"]))
            if stale_refs:
                findings.append(
                    dict(
                        kind="stale_knowledge_dependency",
                        severity="high",
                        capability_id=cap_id,
                        version=manifest["version"],
                        message="能力引用了失效、撤权或过期知识",
                        details=dict(stale_refs=stale_refs),
                    )
                )
                cand_reasons_by_cap[cap_id].append(dict(kind="stale_knowledge_dependency", stale_refs=stale_refs))

        if cap_id not in seen_cap_ids and manifest["status"] == "stable":
            hint_text = " ".join([cap_id, manifest["name"], manifest["domain"], *manifest["triggers"]]).casefold()
            rare_necessary = (cap_id in required_targets) or any(h in hint_text for h in RARE_NECESSARY_HINTS)
            findings.append(
                dict(
                    kind="unused_capability",
                    severity="low",
                    capability_id=cap_id,
                    version=manifest["version"],
                    message="本周期未观测到调用（不自动删除，区分冷门必要能力）",
                    details=dict(rare_but_necessary=rare_necessary, auto_delete=False),
                )
            )

        if cap_id in prev_perms and prev_perms[cap_id] != manifest["permissions"]:
            findings.append(
                dict(
                    kind="permission_change",
                    severity="critical",
                    capability_id=cap_id,
                    version=manifest["version"],
                    message="能力权限声明相对上一基线发生变化，须人工复核",
                    details=dict(previous=prev_perms[cap_id], current=manifest["permissions"]),
                )
            )

    # Duplicate capability detection via trigger overlap
    cap_list = sorted(entries.items())
    for i, (id_a, item_a) in enumerate(cap_list):
        trig_a = {t.strip().casefold() for t in item_a["manifest"]["triggers"] if t.strip()}
        for id_b, item_b in cap_list[i + 1:]:
            trig_b = {t.strip().casefold() for t in item_b["manifest"]["triggers"] if t.strip()}
            overlap = sorted(trig_a & trig_b)
            if overlap:
                findings.append(
                    dict(
                        kind="duplicate_capability",
                        severity="medium",
                        capability_id=id_a,
                        other_capability_id=id_b,
                        message="检测到重复/重叠触发词的能力，建议人工评估合并或拆分",
                        details=dict(overlapping_triggers=overlap, pair=[id_a, id_b]),
                    )
                )

    # Generate candidate proposals (never modifying capability_root / permissions / locks!)
    for cap_id, triggers in sorted(cand_reasons_by_cap.items()):
        manifest = entries[cap_id]["manifest"]
        baseline_ver = manifest["version"]
        reason_kinds = [item["kind"] for item in triggers]
        if "stale_knowledge_dependency" in reason_kinds:
            change_kind = "reference_wiki"
            proposed_ver = _bump_semver(baseline_ver, "patch")
            risk_level = "medium"
            stale_details = next(item["stale_refs"] for item in triggers if item["kind"] == "stale_knowledge_dependency")
            diff = dict(
                manifest_changes=dict(
                    version={"from": baseline_ver, "to": proposed_ver},
                    knowledge_refs={"action": "rebind_to_active_wiki_revisions", "stale": stale_details},
                    permissions={"unchanged": manifest["permissions"]},
                ),
                instruction_changes=dict(
                    baseline_sha256=entries[cap_id]["body_sha256"],
                    baseline_lines=entries[cap_id]["body_lines"],
                    action="reference_wiki_quick_instead_of_stale_or_inline_prose",
                ),
            )
            rationale = "检测到失效/撤权/过期知识引用，建议更新 knowledge_refs 并改用已审 Wiki 摘要指针"
            expected_impact = dict(
                target="stale_knowledge_resolution",
                estimated_instruction_tokens_delta=0,
                requires_deterministic_eval=True,
            )
        else:
            change_kind = "slim_skill_md"
            proposed_ver = _bump_semver(baseline_ver, "patch")
            risk_level = "low" if "low_success_rate" not in reason_kinds else "medium"
            current_tokens = manifest["cost"]["instruction_tokens"]
            target_tokens = max(200, min(current_tokens, 400))
            grp = triggers[0]["group"]
            diff = dict(
                manifest_changes=dict(
                    version={"from": baseline_ver, "to": proposed_ver},
                    cost_instruction_tokens={"from": current_tokens, "to": target_tokens},
                    permissions={"unchanged": manifest["permissions"]},
                ),
                instruction_changes=dict(
                    baseline_sha256=entries[cap_id]["body_sha256"],
                    baseline_lines=entries[cap_id]["body_lines"],
                    action="condense_skill_md_and_link_wiki",
                ),
            )
            rationale = (
                f"样本量={grp['valid_sample_count']}（≥{min_samples}）；"
                f"触发原因={','.join(sorted(set(reason_kinds)))}，"
                f"tokens_in 中位={grp['tokens_in']['median']}，任务成功率={grp['task_evaluation']['success_rate']}"
            )
            expected_impact = dict(
                target="reduce_context_overhead_without_quality_loss",
                estimated_instruction_tokens_delta=target_tokens - current_tokens,
                requires_deterministic_eval=True,
            )

        candidates.append(
            dict(
                capability_id=cap_id,
                baseline_version=baseline_ver,
                proposed_version=proposed_ver,
                change_kind=change_kind,
                risk_level=risk_level,
                rationale=rationale,
                diff=diff,
                expected_impact=expected_impact,
                rollback_plan=_build_rollback_plan(
                    capability_id=cap_id,
                    baseline_version=baseline_ver,
                    capability_snapshot_sha256=cap_snap["snapshot_sha256"],
                    capability_git_head=capability_head,
                ),
                permissions_changed=False,
                approval_state="pending_review",
                auto_published=False,
            )
        )

    return observations, findings, candidates, comparisons


def markdown_evolution_report(result: dict) -> str:
    """渲染无敏感正文、区分工具执行与任务成功的 Skill Evolution 周报。"""
    lines = [
        f"# KCE Skill Evolution 周报 ({result['schedule_bucket']})",
        "",
        f"- 域：`{result['domain_id']}`",
        f"- Job ID：`{result['job_id']}`",
        f"- 基准日期（UTC）：`{result['as_of']}`",
        f"- 输入指纹：`{result['input_hash']}`",
        f"- Git 模式：`{result['git_mode']}`",
        f"- 能力 Git HEAD：`{result['capability_git_head']}`",
        f"- 能力快照 SHA-256：`{result['capability_snapshot_sha256']}`",
        f"- Observatory 状态：`{result['observatory_status']}`",
        "- 自动发布：`false`（仅生成候选能力版本、差异、理由与回滚方案，不自动修改已审能力/APM 锁或扩大权限）",
        "",
        "## 按 capability / version / harness / task_type 聚合指标",
    ]
    if not result["aggregated_groups"]:
        lines.append("- 本周期无能力使用或评测事件。")
    else:
        for grp in result["aggregated_groups"]:
            tool_rate = "未知" if grp["tool_execution"]["success_rate"] is None else f"{grp['tool_execution']['success_rate']:.2%}"
            task_rate = "未知" if grp["task_evaluation"]["success_rate"] is None else f"{grp['task_evaluation']['success_rate']:.2%}"
            tok_med = "未知" if grp["tokens_in"]["median"] is None else str(grp["tokens_in"]["median"])
            lat_med = "未知" if grp["latency_ms"]["median"] is None else f"{grp['latency_ms']['median']}ms"
            obs_flag = f"观察项（有效样本 {grp['valid_sample_count']} < {grp['required_samples']}）" if grp["observation_only"] else f"达标样本（{grp['valid_sample_count']} ≥ {grp['required_samples']}）"
            lines.append(
                f"- `{grp['capability_id']}@{grp['version']}` | harness=`{grp['harness']}` | task_type=`{grp['task_type']}` | "
                f"{obs_flag} | 工具执行成功率=`{tool_rate}` | 任务成功率=`{task_rate}` | "
                f"tokens中位=`{tok_med}` | 延迟中位=`{lat_med}` | 缺失={','.join(grp['missing_dimensions']) or '无'}"
            )

    lines.extend(["", "## 观察项（不足 10 个有效样本，不做自动排序推荐）"])
    if not result["observations"]:
        lines.append("- 无不足样本观察项。")
    else:
        for obs in result["observations"]:
            lines.append(
                f"- `{obs['capability_id']}@{obs['version']}` (`{obs['harness']}` / `{obs['task_type']}`): "
                f"有效样本 {obs['valid_sample_count']}/{obs['required_samples']}，仅作观察记录"
            )

    lines.extend(["", "## 治理检测发现（低成功率/高开销/重复/过期引用/未用能力/权限变化）"])
    if not result["findings"]:
        lines.append("- 未检测到异常发现。")
    else:
        for item in result["findings"]:
            lines.append(f"- [{item['severity']}] `{item['kind']}` on `{item['capability_id']}`: {item['message']}")

    lines.extend(["", "## 候选演进版本（待独立评测与人工审核）"])
    if not result["candidates"]:
        lines.append("- 本周期无满足阈值的候选演进版本。")
    else:
        for cand in result["candidates"]:
            lines.append(
                f"- `{cand['candidate_id']}`: `{cand['capability_id']}` `{cand['baseline_version']}` -> `{cand['proposed_version']}` "
                f"| 变更=`{cand['change_kind']}` | 风险=`{cand['risk_level']}` | 权限变更=`{cand['permissions_changed']}` "
                f"| 审批=`{cand['approval_state']}` | 理由={cand['rationale']} "
                f"| 回滚基线=`{cand['rollback_plan']['baseline_snapshot_sha256']}`"
            )
    return "\n".join(lines) + "\n"


def _compute_input_hash(
    *,
    domain_id: str,
    schedule_bucket: str,
    as_of_date: date,
    capability_head: str | None,
    knowledge_head: str | None,
    capability_snapshot_sha256: str,
    knowledge_snapshot_sha256: str | None,
    observatory_fingerprint: str,
    request_task_types: dict[str, str],
    min_samples: int,
    low_success_threshold: float,
    high_tokens_threshold: int,
    high_calls_threshold: float,
    high_latency_threshold_ms: int,
    baseline_job_id: str | None,
) -> str:
    payload = dict(
        domain_id=domain_id,
        schedule_bucket=schedule_bucket,
        as_of=as_of_date.isoformat(),
        capability_head=capability_head,
        knowledge_head=knowledge_head,
        capability_snapshot_sha256=capability_snapshot_sha256,
        knowledge_snapshot_sha256=knowledge_snapshot_sha256,
        observatory_fingerprint=observatory_fingerprint,
        request_task_types=sorted(request_task_types.items()),
        min_samples=min_samples,
        low_success_threshold=low_success_threshold,
        high_tokens_threshold=high_tokens_threshold,
        high_calls_threshold=high_calls_threshold,
        high_latency_threshold_ms=high_latency_threshold_ms,
        baseline_job_id=baseline_job_id,
    )
    raw = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def run_weekly_evolution(
    capability_root: Path,
    runtime_root: Path,
    domain_id: str,
    *,
    knowledge_root: Path | None = None,
    schedule_bucket: str | None = None,
    as_of: datetime | None = None,
    require_git: bool = False,
    observatory_store=None,
    request_task_types: dict[str, str] | None = None,
    min_samples: int = 10,
    low_success_threshold: float = 0.85,
    high_tokens_threshold: int = 1500,
    high_calls_threshold: float = 4.0,
    high_latency_threshold_ms: int = 2000,
) -> dict:
    """执行单域固定输入 Skill Evolution 周报分析；同输入幂等，不自动改能力或锁。"""
    if type(min_samples) is not int or min_samples < 1:
        raise KCEError("INVALID_ARGUMENT", "最小样本阈值必须为正整数")
    named = [("能力", capability_root), ("运行", runtime_root)]
    if knowledge_root is not None:
        named.append(("知识", knowledge_root))
    resolved = validate_independent_roots(named, message="演进分析根目录必须独立且不重叠")
    c_root, r_root = resolved[0], resolved[1]
    k_root = resolved[2] if knowledge_root is not None else None

    task_map = _validate_request_task_types(request_task_types)
    as_of_dt, bucket = parse_as_of_and_week(as_of, schedule_bucket)
    as_of_date = as_of_dt.date()

    report_rel = f"reports/evolution/{bucket}.md"
    report_path = checked_subpath(r_root, report_rel, "演进路径不允许链接")
    cap_snap = _scan_capabilities(c_root)
    kb_snap = _load_knowledge_status(k_root, domain_id)
    c_head = inspect_git_root(c_root, require_git=require_git)
    k_head = inspect_git_root(k_root, require_git=require_git) if k_root is not None else None
    if kb_snap["authority"] is not None:
        if _authority_stamp(kb_snap["authority"]) != kb_snap["start_stamp"]:
            raise KCEError("CONFLICT", "演进分析期间知识批准状态发生变化")

    events, obs_status, obs_fingerprint = _read_observatory(r_root, domain_id, bucket, observatory_store)

    store = EvolutionStore(r_root, domain_id, create=True)
    baseline = store.latest_completed_job("evolution_weekly", max_bucket=bucket)
    candidate_baseline_id = None if baseline is None else baseline["job_id"]
    if baseline is not None and baseline["schedule_bucket"] == bucket:
        same_snapshot = (
            baseline["capability_snapshot_sha256"] == cap_snap["snapshot_sha256"]
            and baseline["knowledge_snapshot_sha256"] == kb_snap["snapshot_sha256"]
            and baseline["capability_head"] == c_head
            and baseline["knowledge_head"] == k_head
            and baseline["observatory_fingerprint"] == obs_fingerprint
            and baseline["result"].get("as_of") == as_of_date.isoformat()
        )
        if same_snapshot:
            candidate_baseline_id = baseline["result"].get("baseline_job_id")

    input_hash = _compute_input_hash(
        domain_id=domain_id,
        schedule_bucket=bucket,
        as_of_date=as_of_date,
        capability_head=c_head,
        knowledge_head=k_head,
        capability_snapshot_sha256=cap_snap["snapshot_sha256"],
        knowledge_snapshot_sha256=kb_snap["snapshot_sha256"],
        observatory_fingerprint=obs_fingerprint,
        request_task_types=task_map,
        min_samples=min_samples,
        low_success_threshold=low_success_threshold,
        high_tokens_threshold=high_tokens_threshold,
        high_calls_threshold=high_calls_threshold,
        high_latency_threshold_ms=high_latency_threshold_ms,
        baseline_job_id=candidate_baseline_id,
    )

    existing = store.find_completed_job("evolution_weekly", input_hash, bucket)
    if existing is not None:
        if report_path.exists():
            if hashlib.sha256(report_path.read_bytes()).hexdigest() != existing["output_sha256"]:
                raise KCEError("CONFLICT", "已有演进周报文件与记录摘要不一致；禁止静默覆盖")
        else:
            temp_path = write_temp_file(report_path, markdown_evolution_report(existing["result"]).encode("utf-8"))
            temp_path.replace(report_path)
        reused = dict(existing["result"])
        reused["idempotent_reused"] = True
        reused["new_candidates_count"] = 0
        reused["total_candidates_count"] = existing["total_candidates_count"]
        return reused

    groups = _aggregate_groups(events, task_map, min_samples)
    observations, findings, candidates, comparisons = _detect_and_propose(
        cap_snap=cap_snap,
        kb_snap=kb_snap,
        groups=groups,
        baseline_job=baseline,
        as_of_date=as_of_date,
        capability_head=c_head,
        min_samples=min_samples,
        low_success_threshold=low_success_threshold,
        high_tokens_threshold=high_tokens_threshold,
        high_calls_threshold=high_calls_threshold,
        high_latency_threshold_ms=high_latency_threshold_ms,
    )

    if c_head and (k_root is None or k_head):
        git_mode = "git-commit"
    elif c_head or k_head:
        git_mode = "mixed"
    else:
        git_mode = "content-snapshot-not-git-commit"

    job_id = "job-" + uuid4().hex
    for cand in candidates:
        diff_sha = hashlib.sha256(
            json.dumps(cand["diff"], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        cand["candidate_id"] = candidate_key(
            domain_id,
            bucket,
            capability_id=cand["capability_id"],
            baseline_version=cand["baseline_version"],
            proposed_version=cand["proposed_version"],
            change_kind=cand["change_kind"],
            diff_sha256=diff_sha,
        )

    git_diff = dict(
        capability=git_diff_entries(c_root, None if baseline is None else baseline["capability_head"], c_head),
        knowledge=git_diff_entries(k_root, None if baseline is None else baseline["knowledge_head"], k_head) if k_root else [],
    )
    perms_snapshot = {cid: item["manifest"]["permissions"] for cid, item in sorted(cap_snap["entries"].items())}

    result = dict(
        job_id=job_id,
        job_kind="evolution_weekly",
        domain_id=domain_id,
        schedule_bucket=bucket,
        as_of=as_of_date.isoformat(),
        status="completed",
        idempotent_reused=False,
        input_hash=input_hash,
        baseline_job_id=candidate_baseline_id,
        git_mode=git_mode,
        capability_git_head=c_head,
        knowledge_git_head=k_head,
        capability_snapshot_sha256=cap_snap["snapshot_sha256"],
        knowledge_snapshot_sha256=kb_snap["snapshot_sha256"],
        observatory_status=obs_status,
        observatory_fingerprint=obs_fingerprint,
        git_diff=git_diff,
        capability_permissions_snapshot=perms_snapshot,
        aggregated_groups=groups,
        observations=observations,
        distribution_comparisons=comparisons,
        findings=findings,
        candidates=candidates,
        new_candidates_count=len(candidates),
        total_candidates_count=len(candidates),
        auto_published=False,
        permissions_modified=False,
        lock_modified=False,
        report_path=report_rel,
        report_sha256="",
    )
    report_bytes = markdown_evolution_report(result).encode("utf-8")
    report_sha = hashlib.sha256(report_bytes).hexdigest()
    result["report_sha256"] = report_sha

    if kb_snap["authority"] is not None:
        if _authority_stamp(kb_snap["authority"]) != kb_snap["start_stamp"]:
            raise KCEError("CONFLICT", "演进分析写盘前知识批准状态发生变化")

    if report_path.exists():
        current_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
        if current_sha not in store.bucket_output_hashes(bucket):
            raise KCEError("CONFLICT", "已有演进周报文件非本域受控输出；禁止覆盖")

    temp_path = write_temp_file(report_path, report_bytes)

    def replace_report():
        temp_path.replace(report_path)

    try:
        persisted, reused, new_count, total_count = store.persist_completed_job(
            job_id=job_id,
            job_kind="evolution_weekly",
            schedule_bucket=bucket,
            input_hash=input_hash,
            capability_head=c_head,
            knowledge_head=k_head,
            capability_snapshot_sha256=cap_snap["snapshot_sha256"],
            knowledge_snapshot_sha256=kb_snap["snapshot_sha256"],
            observatory_fingerprint=obs_fingerprint,
            started_at=as_of_dt.isoformat(),
            finished_at=datetime.now(timezone.utc).isoformat(),
            output_ref=report_rel,
            output_sha256=report_sha,
            result=result,
            groups=groups,
            candidates=candidates,
            before_commit=replace_report,
        )
    except Exception:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise

    if reused and temp_path.exists():
        temp_path.unlink(missing_ok=True)

    persisted["idempotent_reused"] = reused
    persisted["new_candidates_count"] = new_count
    persisted["total_candidates_count"] = total_count
    return persisted
