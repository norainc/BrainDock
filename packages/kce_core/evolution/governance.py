"""KCE-016：受控 OS 审核身份校验、候选发布、已验 APM 锁锚点与安全回滚。"""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from .._job_utils import checked_dir, checked_subpath, inspect_git_root, validate_independent_roots, write_temp_file
from ..adapters.apm import audit_apm_deployment
from ..capabilities import _files, build_registry, capability_snapshot
from ..errors import KCEError
from ..publication.identity import current_principal
from ..publication.io import atomic_json, checked, strict_json_snapshot
from ..validation import parse_yaml
from .store import EvolutionStore

TARGET_PREFIX = {"codex": ".agents", "claude": ".claude"}


def _validate_policy_file(path: Path, domain_id: str) -> dict:
    policy, _ = strict_json_snapshot(path)
    if set(policy) != {"version", "domain_id", "reviewers"} or type(policy.get("version")) is not int or policy["version"] != 1:
        raise KCEError("UNSUPPORTED", "能力审核策略格式未验证")
    if policy["domain_id"] != domain_id:
        raise KCEError("FORBIDDEN", "能力审核策略不属于当前域")
    reviewers = policy["reviewers"]
    if (
        not isinstance(reviewers, list)
        or not 1 <= len(reviewers) <= 64
        or any(not isinstance(value, str) or not re.fullmatch(r"os-[0-9a-f]{64}", value) for value in reviewers)
    ):
        raise KCEError("UNAVAILABLE", "能力审核身份策略无效")
    return policy


def bootstrap_capability_review(capability_root: Path, domain_id: str, *, reviewers: list[str] | None = None) -> dict:
    """仅受信部署者调用：初始化能力域受控审核白名单，不覆盖既有策略。"""
    c_root = checked_dir(capability_root, "能力")
    if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
        raise KCEError("INVALID_ARGUMENT", "能力域标识无效")
    control = checked(c_root, ".capabilities")
    try:
        control.mkdir(mode=0o755, exist_ok=True)
    except OSError:
        raise KCEError("UNAVAILABLE", "能力审核控制目录不可用") from None
    policy_path = checked(c_root, ".capabilities/review-policy.json")
    if policy_path.exists():
        raise KCEError("CONFLICT", "能力审核策略已存在，禁止覆盖")
    allowed = list(reviewers) if reviewers is not None else [current_principal(domain_id)]
    policy = dict(version=1, domain_id=domain_id, reviewers=allowed)
    atomic_json(policy_path, policy, initial=True)
    return policy


def _authorize_reviewer(domain_id: str, *, capability_root: Path | None = None, knowledge_root: Path | None = None) -> str:
    actor = current_principal(domain_id)
    found_policy = False
    if capability_root is not None:
        c_root = checked_dir(capability_root, "能力")
        cap_policy = checked(c_root, ".capabilities/review-policy.json")
        if cap_policy.exists():
            found_policy = True
            if actor not in _validate_policy_file(cap_policy, domain_id)["reviewers"]:
                raise KCEError("FORBIDDEN", "当前 OS 身份没有能力审核权限")
    if knowledge_root is not None:
        k_root = checked_dir(knowledge_root, "知识")
        kb_policy = checked(k_root, ".knowledge/review-policy.json")
        if kb_policy.exists():
            found_policy = True
            if actor not in _validate_policy_file(kb_policy, domain_id)["reviewers"]:
                raise KCEError("FORBIDDEN", "当前 OS 身份没有知识/能力审核权限")
    if not found_policy:
        raise KCEError("FORBIDDEN", "缺少受控审核策略，拒绝操作")
    return actor


def review_candidate(
    runtime_root: Path,
    domain_id: str,
    *,
    candidate_id: str,
    decision: str,
    capability_root: Path | None = None,
    knowledge_root: Path | None = None,
    reason: str | None = None,
) -> dict:
    """人工 OS 身份审核演进候选；未通过确定性评测或含越权均禁止批准。"""
    if decision not in {"approve", "reject"}:
        raise KCEError("INVALID_ARGUMENT", "审核决定必须为 approve 或 reject")
    actor = _authorize_reviewer(domain_id, capability_root=capability_root, knowledge_root=knowledge_root)
    r_root = checked_dir(runtime_root, "运行")
    store = EvolutionStore(r_root, domain_id, create=False)
    approval_state = "approved" if decision == "approve" else "rejected"
    status = "approved" if decision == "approve" else "rejected"
    return store.update_candidate_review(
        candidate_id,
        approval_state=approval_state,
        status=status,
        reviewer_ref=actor,
        reviewed_at=datetime.now(timezone.utc).isoformat(),
        review_reason=reason,
    )


def _copy_tree_bytes(source_root: Path, dest_root: Path, files: dict[str, bytes], *, skip_prefixes: tuple[str, ...] = ()):
    dest_root.mkdir(parents=True, exist_ok=True)
    for rel, data in sorted(files.items()):
        if any(rel == prefix or rel.startswith(prefix + "/") for prefix in skip_prefixes):
            continue
        target = checked_subpath(dest_root, rel, "目标路径不允许链接")
        temp = write_temp_file(target, data)
        temp.replace(target)


def _sync_tree_exact(target_root: Path, expected_files: dict[str, bytes], *, preserve_prefixes: tuple[str, ...] = (".git",)):
    _, current_files = _files(target_root, ignore_root_git=True)
    for rel in sorted(current_files):
        if any(rel == p or rel.startswith(p + "/") for p in preserve_prefixes):
            continue
        if rel not in expected_files:
            path = checked_subpath(target_root, rel, "目标路径不允许链接")
            path.unlink(missing_ok=True)
    for rel, data in sorted(expected_files.items()):
        if any(rel == p or rel.startswith(p + "/") for p in preserve_prefixes):
            continue
        target = checked_subpath(target_root, rel, "目标路径不允许链接")
        temp = write_temp_file(target, data)
        temp.replace(target)
    # 清理非空以外的残留空目录
    for directory, dirs, files in os.walk(target_root, topdown=False, followlinks=False):
        rel_dir = Path(directory).relative_to(target_root).as_posix()
        if rel_dir == "." or any(rel_dir == p or rel_dir.startswith(p + "/") for p in preserve_prefixes):
            continue
        if not any(Path(directory).iterdir()):
            Path(directory).rmdir()


def _expected_apm_files(capability_root: Path, lock_path: Path) -> dict[str, str]:
    lock = parse_yaml(lock_path.read_text(encoding="utf-8"))
    targets = lock.get("manifest_targets")
    if not isinstance(targets, list) or not targets or any(t not in TARGET_PREFIX for t in targets):
        raise KCEError("UNSUPPORTED", "未验证的 APM manifest_targets")
    skills_dir = capability_root / ".apm/skills"
    if not skills_dir.is_dir():
        skills_dir = capability_root / "skills"
    if not skills_dir.is_dir():
        raise KCEError("UNAVAILABLE", "能力包缺少 skills 目录")
    _, skill_files = _files(skills_dir, ignore_root_git=True)
    expected = {}
    for target in targets:
        prefix = TARGET_PREFIX[target]
        for rel, data in skill_files.items():
            expected[f"{prefix}/skills/{rel}"] = hashlib.sha256(data).hexdigest()
    return expected


def record_verified_deployment_anchor(
    runtime_root: Path,
    domain_id: str,
    *,
    capability_root: Path,
    consumer_root: Path | None = None,
    expected_lock_sha256: str | None = None,
    expected_files: dict[str, str] | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """记录经过 Registry 与原生 APM 审计核验的基线部署锚点，供后续回滚验证。"""
    c_root, r_root = validate_independent_roots(
        [("能力", capability_root), ("运行", runtime_root)],
        message="能力与运行目录必须独立",
    )
    cap_snap = capability_snapshot(c_root)
    build_registry(c_root, domain_id=domain_id, expected_snapshot=cap_snap)
    cap_head = inspect_git_root(c_root, require_git=False)

    consumer_str = None
    lock_sha = None
    exp_files = None
    lock_bytes = None
    if consumer_root is not None:
        cons_root = checked_dir(consumer_root, "消费目标")
        if cons_root.is_relative_to(c_root) or c_root.is_relative_to(cons_root):
            raise KCEError("FORBIDDEN", "消费目标不得与能力源重叠")
        audit = audit_apm_deployment(
            cons_root,
            expected_lock_sha256=expected_lock_sha256,
            expected_files=expected_files,
        )
        lock_path = checked_subpath(cons_root, "apm.lock.yaml", "APM 锁不允许链接")
        lock_bytes = lock_path.read_bytes()
        if hashlib.sha256(lock_bytes).hexdigest() != audit["lock_sha256"]:
            raise KCEError("CONFLICT", "APM 锁摘要在读取期间变化")
        consumer_str = str(cons_root)
        lock_sha = audit["lock_sha256"]
        exp_files = dict(audit["verified_files"])

    store = EvolutionStore(r_root, domain_id, create=True)
    deployment_id = "dep-" + uuid4().hex
    anchor_dir = checked_subpath(r_root, f"evolution_anchors/{deployment_id}", "锚点路径不允许链接")
    source_dir = anchor_dir / "source"
    _, files = _files(c_root, ignore_root_git=True)
    _copy_tree_bytes(c_root, source_dir, files)
    if capability_snapshot(source_dir) != cap_snap:
        raise KCEError("CONFLICT", "锚点快照完整性校验失败")
    if lock_bytes is not None:
        lock_backup = anchor_dir / "apm.lock.yaml"
        temp = write_temp_file(lock_backup, lock_bytes)
        temp.replace(lock_backup)

    record = dict(
        deployment_id=deployment_id,
        capability_root_hash=hashlib.sha256(str(c_root).encode("utf-8")).hexdigest(),
        capability_snapshot_sha256=cap_snap,
        capability_git_head=cap_head,
        consumer_root=consumer_str,
        apm_lock_sha256=lock_sha,
        expected_files=exp_files,
        action="anchor",
        candidate_id=None,
        actor_ref=current_principal(domain_id),
        idempotency_key=idempotency_key,
        anchor_dir=f"evolution_anchors/{deployment_id}",
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    stored, reused = store.record_deployment(record)
    stored["idempotent_reused"] = reused
    return stored


def publish_candidate(
    runtime_root: Path,
    domain_id: str,
    *,
    candidate_id: str,
    capability_root: Path,
    candidate_root: Path,
    knowledge_root: Path | None = None,
    consumer_root: Path | None = None,
    apm_installer=None,
    expected_baseline_snapshot: str | None = None,
    expected_candidate_sha256: str | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """仅在人工 OS 审核通过与确定性评测通过后发布候选；更新 CHANGELOG 并核验 APM 锁。"""
    actor = _authorize_reviewer(domain_id, capability_root=capability_root, knowledge_root=knowledge_root)
    c_root, cand_root, r_root = validate_independent_roots(
        [("能力", capability_root), ("候选能力", candidate_root), ("运行", runtime_root)],
        message="发布目录必须独立且不重叠",
    )
    store = EvolutionStore(r_root, domain_id, create=False)
    if idempotency_key is not None:
        existing = store.find_deployment_by_idempotency_key(idempotency_key)
        if existing is not None:
            existing["idempotent_reused"] = True
            return existing

    candidate = store.get_candidate(candidate_id)
    if candidate is None:
        raise KCEError("NOT_FOUND", "候选版本不存在")
    if candidate["approval_state"] != "approved":
        raise KCEError("APPROVAL_REQUIRED", "候选尚未获得人工批准，禁止发布")
    if candidate["deterministic_eval_status"] != "pass" or candidate["status"] in {"rejected", "closed"}:
        raise KCEError("CONFLICT", "候选未通过确定性评测或已关闭，禁止发布")
    if candidate["permissions_changed"]:
        raise KCEError("FORBIDDEN", "包含权限变更的候选禁止自动发布")

    cand_snap = capability_snapshot(cand_root)
    evaluated_snap = candidate.get("evaluated_candidate_snapshot_sha256")
    if evaluated_snap is not None and cand_snap != evaluated_snap:
        raise KCEError("CONFLICT", "候选内容在评测或审核后发生漂移，禁止发布")
    if expected_candidate_sha256 is not None and cand_snap != expected_candidate_sha256:
        raise KCEError("CONFLICT", "候选快照与批准摘要不一致")
    build_registry(cand_root, domain_id=domain_id, expected_snapshot=cand_snap)

    base_snap = capability_snapshot(c_root)
    if expected_baseline_snapshot is not None and base_snap != expected_baseline_snapshot:
        raise KCEError("CONFLICT", "能力库基线快照已漂移，拒绝覆盖")
    build_registry(c_root, domain_id=domain_id, expected_snapshot=base_snap)
    cap_head = inspect_git_root(c_root, require_git=False)

    deployment_id = "dep-" + uuid4().hex
    backup_dir = checked_subpath(r_root, f"evolution_backups/{deployment_id}", "备份路径不允许链接")
    _, base_files = _files(c_root, ignore_root_git=True)
    _copy_tree_bytes(c_root, backup_dir / "source", base_files)

    _, cand_files = _files(cand_root, ignore_root_git=True)
    merged_files = dict(base_files)
    for rel, data in cand_files.items():
        if rel.startswith(".capabilities/") or rel == ".capabilities":
            continue
        merged_files[rel] = data

    changelog_rel = "CHANGELOG.md"
    prev_changelog = merged_files.get(changelog_rel, b"").decode("utf-8", errors="replace")
    entry_line = (
        f"- {datetime.now(timezone.utc).date().isoformat()} | `{candidate['capability_id']}` "
        f"`{candidate['baseline_version']}` -> `{candidate['proposed_version']}` "
        f"(candidate=`{candidate_id}`, reviewer=`{actor}`)\n"
    )
    new_changelog = (prev_changelog.rstrip("\n") + "\n" + entry_line) if prev_changelog.strip() else ("# Capability Changelog\n\n" + entry_line)
    merged_files[changelog_rel] = new_changelog.encode("utf-8")

    _sync_tree_exact(c_root, merged_files, preserve_prefixes=(".git", ".capabilities"))
    new_snap = capability_snapshot(c_root)
    build_registry(c_root, domain_id=domain_id, expected_snapshot=new_snap)

    new_lock_sha = None
    new_expected_files = None
    consumer_str = None
    if consumer_root is not None:
        cons_root = checked_dir(consumer_root, "消费目标")
        if apm_installer is None:
            _sync_tree_exact(c_root, base_files, preserve_prefixes=(".git",))
            raise KCEError("INVALID_ARGUMENT", "更新消费目标必须提供受控 apm_installer")
        try:
            apm_installer(cons_root, mode="publish")
            lock_path = checked_subpath(cons_root, "apm.lock.yaml", "APM 锁不允许链接")
            new_lock_sha = hashlib.sha256(lock_path.read_bytes()).hexdigest()
            new_expected_files = _expected_apm_files(c_root, lock_path)
            audit_apm_deployment(cons_root, expected_lock_sha256=new_lock_sha, expected_files=new_expected_files)
            consumer_str = str(cons_root)
        except Exception as exc:
            _sync_tree_exact(c_root, base_files, preserve_prefixes=(".git",))
            store.record_deployment(
                dict(
                    deployment_id="dep-" + uuid4().hex,
                    capability_root_hash=hashlib.sha256(str(c_root).encode("utf-8")).hexdigest(),
                    capability_snapshot_sha256=base_snap,
                    capability_git_head=cap_head,
                    consumer_root=str(cons_root),
                    apm_lock_sha256=None,
                    expected_files=None,
                    action="publish_failed",
                    candidate_id=candidate_id,
                    actor_ref=actor,
                    idempotency_key=None,
                    created_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            if isinstance(exc, KCEError):
                raise
            raise KCEError("UNAVAILABLE", "APM 分发或审计失败，已恢复能力基线") from None

    store.update_candidate_status(candidate_id, status="published")
    deployment = dict(
        deployment_id=deployment_id,
        capability_root_hash=hashlib.sha256(str(c_root).encode("utf-8")).hexdigest(),
        capability_snapshot_sha256=new_snap,
        capability_git_head=cap_head,
        consumer_root=consumer_str,
        apm_lock_sha256=new_lock_sha,
        expected_files=new_expected_files,
        action="publish",
        status="published",
        candidate_id=candidate_id,
        actor_ref=actor,
        idempotency_key=idempotency_key,
        baseline_snapshot_sha256=base_snap,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    stored, reused = store.record_deployment(deployment)
    stored["idempotent_reused"] = reused
    return stored


def rollback_capability(
    runtime_root: Path,
    domain_id: str,
    *,
    anchor_deployment_id: str,
    capability_root: Path,
    knowledge_root: Path | None = None,
    consumer_root: Path | None = None,
    apm_installer=None,
    idempotency_key: str | None = None,
) -> dict:
    """按已验基线与 APM 原生锁回滚能力；幂等且失败关闭。"""
    actor = _authorize_reviewer(domain_id, capability_root=capability_root, knowledge_root=knowledge_root)
    c_root, r_root = validate_independent_roots(
        [("能力", capability_root), ("运行", runtime_root)],
        message="能力与运行目录必须独立",
    )
    store = EvolutionStore(r_root, domain_id, create=False)
    if idempotency_key is not None:
        existing = store.find_deployment_by_idempotency_key(idempotency_key)
        if existing is not None:
            existing["idempotent_reused"] = True
            return existing

    anchor = store.get_deployment(anchor_deployment_id)
    if anchor is None:
        raise KCEError("NOT_FOUND", "回滚锚点不存在")
    if anchor.get("action") != "anchor":
        raise KCEError("INVALID_ARGUMENT", "指定的部署记录不是有效基线锚点")

    anchor_dir = checked_subpath(r_root, anchor["anchor_dir"], "锚点路径不允许链接")
    source_dir = anchor_dir / "source"
    if not source_dir.is_dir() or capability_snapshot(source_dir) != anchor["capability_snapshot_sha256"]:
        raise KCEError("CONFLICT", "锚点源快照已损坏或漂移")

    anchor_lock_bytes = None
    if consumer_root is not None:
        if not anchor.get("apm_lock_sha256") or not anchor.get("expected_files"):
            raise KCEError("CONFLICT", "基线锚点缺少已验 APM 锁信息")
        anchor_lock_path = anchor_dir / "apm.lock.yaml"
        if not anchor_lock_path.is_file():
            raise KCEError("UNAVAILABLE", "锚点 APM 锁备份缺失")
        anchor_lock_bytes = anchor_lock_path.read_bytes()
        if hashlib.sha256(anchor_lock_bytes).hexdigest() != anchor["apm_lock_sha256"]:
            raise KCEError("CONFLICT", "锚点 APM 锁备份校验失败")

    # 检查是否已处于精确基线状态（含源快照与 APM 审计）
    cur_snap = capability_snapshot(c_root)
    already_baseline = cur_snap == anchor["capability_snapshot_sha256"]
    if already_baseline and consumer_root is not None:
        cons_root = checked_dir(consumer_root, "消费目标")
        try:
            audit_apm_deployment(
                cons_root,
                expected_lock_sha256=anchor["apm_lock_sha256"],
                expected_files=anchor["expected_files"],
            )
        except KCEError:
            already_baseline = False

    if already_baseline:
        return dict(
            deployment_id=anchor["deployment_id"],
            status="already_at_baseline",
            idempotent_reused=True,
            capability_snapshot_sha256=cur_snap,
            apm_lock_sha256=anchor.get("apm_lock_sha256"),
        )

    rollback_id = "dep-" + uuid4().hex
    backup_dir = checked_subpath(r_root, f"evolution_rollbacks/{rollback_id}", "回滚备份路径不允许链接")
    _, cur_files = _files(c_root, ignore_root_git=True)
    _copy_tree_bytes(c_root, backup_dir / "source", cur_files)

    _, anchor_files = _files(source_dir, ignore_root_git=True)
    _sync_tree_exact(c_root, anchor_files, preserve_prefixes=(".git",))
    restored_snap = capability_snapshot(c_root)
    if restored_snap != anchor["capability_snapshot_sha256"]:
        raise KCEError("CONFLICT", "能力目录回滚后快照不一致")
    build_registry(c_root, domain_id=domain_id, expected_snapshot=restored_snap)

    consumer_str = None
    if consumer_root is not None:
        cons_root = checked_dir(consumer_root, "消费目标")
        if apm_installer is None:
            raise KCEError("INVALID_ARGUMENT", "APM 回滚必须提供受控 apm_installer")
        lock_target = checked_subpath(cons_root, "apm.lock.yaml", "APM 锁不允许链接")
        temp_lock = write_temp_file(lock_target, anchor_lock_bytes)
        temp_lock.replace(lock_target)
        try:
            apm_installer(cons_root, mode="rollback")
            audit_apm_deployment(
                cons_root,
                expected_lock_sha256=anchor["apm_lock_sha256"],
                expected_files=anchor["expected_files"],
            )
            consumer_str = str(cons_root)
        except Exception as exc:
            store.record_deployment(
                dict(
                    deployment_id="dep-" + uuid4().hex,
                    capability_root_hash=hashlib.sha256(str(c_root).encode("utf-8")).hexdigest(),
                    capability_snapshot_sha256=restored_snap,
                    capability_git_head=inspect_git_root(c_root, require_git=False),
                    consumer_root=str(cons_root),
                    apm_lock_sha256=anchor["apm_lock_sha256"],
                    expected_files=anchor["expected_files"],
                    action="rollback_failed",
                    candidate_id=None,
                    actor_ref=actor,
                    idempotency_key=None,
                    created_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            if isinstance(exc, KCEError):
                raise
            raise KCEError("UNAVAILABLE", "APM 回滚恢复或审计失败，保留现场") from None

    for cand in store.list_candidates(status="published"):
        store.update_candidate_status(cand["candidate_id"], status="rolled_back")

    deployment = dict(
        deployment_id=rollback_id,
        capability_root_hash=hashlib.sha256(str(c_root).encode("utf-8")).hexdigest(),
        capability_snapshot_sha256=restored_snap,
        capability_git_head=inspect_git_root(c_root, require_git=False),
        consumer_root=consumer_str,
        apm_lock_sha256=anchor.get("apm_lock_sha256"),
        expected_files=anchor.get("expected_files"),
        action="rollback",
        status="rolled_back",
        anchor_deployment_id=anchor_deployment_id,
        actor_ref=actor,
        idempotency_key=idempotency_key,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    stored, reused = store.record_deployment(deployment)
    stored["idempotent_reused"] = reused
    return stored
