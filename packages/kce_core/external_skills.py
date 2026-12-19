"""外部 Skill 双模映射（reference / archived）与换机一键恢复（KCE-P06）。

安全与合规边界：
- 不自动联网拉取或自动执行外部脚本/hooks；
- 强制登记 source_url、pinned_ref 与 license；
- archived 模式在 capabilities/vendor/<skill_id>/ 留存防删库快照并锁定逐文件 SHA-256，
  换机或上游删库后通过 restore 校验哈希并离线还原至 capabilities/active/<skill_id>/；
- 拒绝符号链接、目录穿越、秘密形状与篡改存档（fail-closed）。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

from .deployment import load_deployment
from .derived_fts import DerivedFTSIndex
from .errors import KCEError
from .observatory.store import EventStore
from .personal_governance import contains_secret_shape
from .publication.authority import PublicationAuthority
from .publication.io import atomic_json, checked
from ._compat import is_junction

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_NAME = "external-skills.json"
SKILL_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,48}$")
URL_RE = re.compile(r"^https://[^\s]{4,512}$")
LICENSE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SCRIPT_SUFFIXES = frozenset({".py", ".sh", ".ps1", ".bat", ".cmd", ".js", ".ts", ".mjs", ".cjs"})
SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv"})
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_FILES = 200


def _ensure_safe_dir(path: Path) -> Path:
    if path.is_symlink() or is_junction(path):
        raise KCEError("FORBIDDEN", "能力路径不允许符号链接")
    resolved = path.resolve()
    if not resolved.is_dir():
        raise KCEError("INVALID_ARGUMENT", "能力目录不存在")
    return resolved


def _load_manifest(capability_root: Path) -> dict:
    manifest_path = checked(capability_root, MANIFEST_NAME)
    if not manifest_path.exists():
        return dict(version=1, skills={})
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise KCEError("UNAVAILABLE", "外部 Skill 清单损坏，拒绝继续") from None
    if (not isinstance(data, dict) or data.get("version") != 1
            or not isinstance(data.get("skills"), dict)):
        raise KCEError("UNAVAILABLE", "外部 Skill 清单格式无效")
    return data


def _tree_digest(files: list[dict]) -> str:
    payload = json.dumps(
        sorted(((f["path"], f["sha256"]) for f in files), key=lambda item: item[0]),
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _collect_local_files(source_path: Path) -> tuple[list[tuple[str, bytes]], bool]:
    """安全扫描本地待存档的 Skill 文件或目录；拒绝符号链接、超限与秘密形状。"""
    if source_path.is_symlink() or is_junction(source_path):
        raise KCEError("FORBIDDEN", "外部 Skill 源路径不允许符号链接")
    resolved = source_path.resolve()
    if not resolved.exists():
        raise KCEError("INVALID_ARGUMENT", "外部 Skill 本地源路径不存在")

    collected: list[tuple[str, bytes]] = []
    contains_scripts = False

    if resolved.is_file():
        raw = resolved.read_bytes()
        if len(raw) > MAX_FILE_BYTES:
            raise KCEError("BUDGET_EXCEEDED", "外部 Skill 单文件超过大小上限")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        if text and contains_secret_shape(text) is not None:
            raise KCEError("FORBIDDEN", "外部 Skill 内容包含疑似秘密形状，拒绝留存")
        if resolved.suffix.lower() in SCRIPT_SUFFIXES:
            contains_scripts = True
        collected.append((resolved.name, raw))
        return collected, contains_scripts

    # 目录遍历
    for item in sorted(resolved.rglob("*"), key=lambda p: p.as_posix()):
        if item.is_symlink() or is_junction(item):
            raise KCEError("FORBIDDEN", "外部 Skill 源目录包含符号链接，拒绝留存")
        rel_parts = item.relative_to(resolved).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if item.is_dir():
            continue
        if len(collected) >= MAX_ARCHIVE_FILES:
            raise KCEError("BUDGET_EXCEEDED", "外部 Skill 文件数超过上限")
        raw = item.read_bytes()
        if len(raw) > MAX_FILE_BYTES:
            raise KCEError("BUDGET_EXCEEDED", "外部 Skill 单文件超过大小上限")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        if text and contains_secret_shape(text) is not None:
            raise KCEError("FORBIDDEN", f"外部 Skill 文件 {item.name} 包含疑似秘密形状，拒绝留存")
        if item.suffix.lower() in SCRIPT_SUFFIXES:
            contains_scripts = True
        collected.append((item.relative_to(resolved).as_posix(), raw))

    if not collected:
        raise KCEError("INVALID_ARGUMENT", "外部 Skill 源目录为空")
    return collected, contains_scripts


def register_external_skill(
    capability_root: Path,
    *,
    skill_id: str,
    mode: str,
    source_url: str,
    pinned_ref: str,
    license_id: str,
    local_source: Path | None = None,
    expected_sha256: str | None = None,
    clock=None,
) -> dict:
    """登记外部 Skill（reference 链接映射 或 archived 本地防删库存档）。"""
    cap_root = _ensure_safe_dir(Path(capability_root))
    if not isinstance(skill_id, str) or not SKILL_ID_RE.fullmatch(skill_id):
        raise KCEError("INVALID_ARGUMENT", "skill_id 格式无效")
    if mode not in ("reference", "archived"):
        raise KCEError("INVALID_ARGUMENT", "mode 必须为 reference 或 archived")
    if not isinstance(source_url, str) or not URL_RE.fullmatch(source_url.strip()):
        raise KCEError("INVALID_ARGUMENT", "source_url 必须为合法 https:// 地址")
    if not isinstance(pinned_ref, str) or not 1 <= len(pinned_ref.strip()) <= 128:
        raise KCEError("INVALID_ARGUMENT", "pinned_ref 不可为空（请固定 commit 或 tag）")
    if not isinstance(license_id, str) or not LICENSE_RE.fullmatch(license_id.strip()):
        raise KCEError("INVALID_ARGUMENT", "license 标识无效")

    manifest = _load_manifest(cap_root)
    if skill_id in manifest["skills"]:
        raise KCEError("CONFLICT", f"外部 Skill 已登记，拒绝覆盖: {skill_id}")

    now = (clock or (lambda: datetime.now(timezone.utc)))().strftime("%Y-%m-%dT%H:%M:%SZ")
    files_meta: list[dict] = []
    contains_scripts = False
    archived_path: str | None = None
    archive_sha256: str | None = None

    if mode == "archived":
        if local_source is None:
            raise KCEError("INVALID_ARGUMENT", "archived 模式必须提供已审核的本地源路径 local_source")
        collected, contains_scripts = _collect_local_files(Path(local_source))
        vendor_root = checked(cap_root, f"vendor/{skill_id}")
        if vendor_root.exists():
            raise KCEError("CONFLICT", f"本地存档目录已存在: vendor/{skill_id}")
        vendor_root.mkdir(parents=True, exist_ok=True)
        for rel_file, raw in collected:
            dest = checked(vendor_root, rel_file)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            files_meta.append(dict(path=rel_file, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)))
        archive_sha256 = _tree_digest(files_meta)
        archived_path = f"vendor/{skill_id}"
    else:
        if expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or not SHA256_RE.fullmatch(expected_sha256):
                raise KCEError("INVALID_ARGUMENT", "expected_sha256 须为 64 位小写十六进制摘要")
            archive_sha256 = expected_sha256
        elif local_source is not None:
            collected, contains_scripts = _collect_local_files(Path(local_source))
            files_meta = [dict(path=rel_file, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
                          for rel_file, raw in collected]
            archive_sha256 = _tree_digest(files_meta)

    entry = dict(
        id=skill_id,
        mode=mode,
        source_url=source_url.strip(),
        pinned_ref=pinned_ref.strip(),
        license=license_id.strip(),
        archived_path=archived_path,
        archive_sha256=archive_sha256,
        files=files_meta,
        contains_scripts=contains_scripts,
        script_execution="disabled_by_default",
        registered_at=now,
    )
    manifest["skills"][skill_id] = entry
    atomic_json(checked(cap_root, MANIFEST_NAME), manifest)
    return entry


def list_external_skills(capability_root: Path) -> list[dict]:
    cap_root = _ensure_safe_dir(Path(capability_root))
    manifest = _load_manifest(cap_root)
    return [manifest["skills"][k] for k in sorted(manifest["skills"])]


def verify_and_restore_external_skills(capability_root: Path, *, materialize_active: bool = True) -> dict:
    """核验全部外部 Skill 存档完整性，并将已验 archived 快照离线还原至 capabilities/active/<id>/。"""
    cap_root = _ensure_safe_dir(Path(capability_root))
    manifest = _load_manifest(cap_root)
    restored, reference_only, failed = [], [], []

    for skill_id in sorted(manifest["skills"]):
        entry = manifest["skills"][skill_id]
        mode = entry.get("mode")
        if mode == "reference":
            reference_only.append(dict(
                id=skill_id,
                status="reference_unfetched",
                source_url=entry.get("source_url"),
                pinned_ref=entry.get("pinned_ref"),
                license=entry.get("license"),
            ))
            continue

        archived_rel = entry.get("archived_path") or f"vendor/{skill_id}"
        vendor_dir = checked(cap_root, archived_rel)
        if not vendor_dir.is_dir():
            failed.append(dict(id=skill_id, status="missing", message=f"存档目录缺失: {archived_rel}"))
            continue

        actual_files: list[dict] = []
        tampered = False
        error_msg = ""
        for fmeta in entry.get("files", []):
            rel_file = fmeta["path"]
            try:
                fpath = checked(vendor_dir, rel_file)
                if not fpath.is_file():
                    tampered, error_msg = True, f"存档文件缺失: {rel_file}"
                    break
                raw = fpath.read_bytes()
                actual_sha = hashlib.sha256(raw).hexdigest()
                if actual_sha != fmeta["sha256"]:
                    tampered, error_msg = True, f"存档文件哈希不匹配: {rel_file}"
                    break
                actual_files.append(dict(path=rel_file, sha256=actual_sha))
            except KCEError as err:
                tampered, error_msg = True, str(err)
                break

        if not tampered and _tree_digest(actual_files) != entry.get("archive_sha256"):
            tampered, error_msg = True, "存档整体摘要不匹配"

        if tampered:
            failed.append(dict(id=skill_id, status="corrupt", message=error_msg))
            continue

        active_rel = f"active/{skill_id}"
        if materialize_active:
            active_dir = checked(cap_root, active_rel)
            active_dir.mkdir(parents=True, exist_ok=True)
            for fmeta in entry.get("files", []):
                rel_file = fmeta["path"]
                src = checked(vendor_dir, rel_file)
                dst = checked(active_dir, rel_file)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())

        restored.append(dict(
            id=skill_id,
            status="restored" if materialize_active else "verified",
            active_path=active_rel if materialize_active else None,
            archive_sha256=entry.get("archive_sha256"),
            contains_scripts=bool(entry.get("contains_scripts")),
            license=entry.get("license"),
        ))

    return dict(
        ok=len(failed) == 0,
        restored=restored,
        reference_only=reference_only,
        failed=failed,
    )


def restore_personal_workspace(
    config_path: Path,
    *,
    harness: str = "codex",
    governance_mode: str = "draft_visible",
    materialize_active: bool = True,
) -> dict:
    """换机一键离线恢复：重建派生 FTS5 + 准备事件库 + 核验/还原外部 Skill 存档 + 输出宿主接入片段。"""
    cfg = Path(config_path).resolve()
    deployment = load_deployment(cfg)
    authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)

    deployment.runtime_root.mkdir(parents=True, exist_ok=True)
    fts = DerivedFTSIndex(deployment.runtime_root / "derived_fts.sqlite3", deployment.domain_id, auto_sync=True)
    fts_stats = fts.sync(authority)
    EventStore(deployment.runtime_root, deployment.domain_id, create=True)

    skills_report = verify_and_restore_external_skills(
        deployment.capability_root,
        materialize_active=materialize_active,
    )
    if not skills_report["ok"]:
        raise KCEError("CONFLICT", f"外部 Skill 存档完整性校验失败，已中止恢复: {skills_report['failed']}")

    py = Path(sys.executable).as_posix()
    mcp_script_path = REPO_ROOT / "scripts" / "kce-mcp.py"
    hook_script_path = REPO_ROOT / "scripts" / "braindock-hook.py"
    abs_cfg = cfg.as_posix()

    if mcp_script_path.is_file():
        mcp_args = ["-I", mcp_script_path.as_posix(), "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]
    else:
        mcp_args = ["-I", "-m", "kce_core.entrypoints.mcp", "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]
    if hook_script_path.is_file():
        hook_cmd = f'"{py}" -I "{hook_script_path.as_posix()}" --config "{abs_cfg}" --harness {harness}'
    else:
        hook_cmd = f'"{py}" -I -m kce_core.entrypoints.hook --config "{abs_cfg}" --harness {harness}'

    return dict(
        domain_id=deployment.domain_id,
        config=abs_cfg,
        fts=fts_stats,
        external_skills=skills_report,
        mcp_snippet={
            "mcpServers": {
                "braindock": {
                    "command": py,
                    "args": mcp_args,
                }
            }
        },
        hook_snippet={
            "command": hook_cmd
        },
    )
