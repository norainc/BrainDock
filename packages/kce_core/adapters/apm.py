"""固定 APM 0.39.1 的只读生成物审计；不生成锁、不安装、不 compile。"""
import hashlib
from pathlib import Path
import re

from ..capabilities import _files
from ..deployment import resolve_within
from ..errors import KCEError
from ..validation import parse_yaml
from .._compat import is_junction


def audit_apm_deployment(root: Path, *, expected_lock_sha256: str, expected_files: dict) -> dict:
    """可信部署者提供审核过的原生锁 hash 和全部预期 Skill 文件 hash。"""
    if (not isinstance(expected_lock_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_lock_sha256)
        or not isinstance(expected_files, dict) or not expected_files):
        raise KCEError("INVALID_ARGUMENT", "需要已审核锁和生成物清单")
    expected_files = dict(expected_files)
    root = Path(root).absolute()
    for part in [root, *root.parents]:
        if part.is_symlink() or is_junction(part):
            raise KCEError("FORBIDDEN", "APM 根不得使用链接")
    lock_path = root / "apm.lock.yaml"
    if lock_path.is_symlink() or is_junction(lock_path):
        raise KCEError("FORBIDDEN", "APM 锁不得使用链接")

    def lock_bytes():
        try:
            data = lock_path.read_bytes()
        except OSError:
            raise KCEError("UNAVAILABLE", "原生 APM 锁不可用") from None
        if hashlib.sha256(data).hexdigest() != expected_lock_sha256:
            raise KCEError("CONFLICT", "原生 APM 锁已漂移")
        return data

    raw = lock_bytes()
    try:
        lock = parse_yaml(raw.decode("utf-8"))
    except UnicodeError:
        raise KCEError("INVALID_ARGUMENT", "APM 锁编码无效") from None
    if (not isinstance(lock, dict) or lock.get("lockfile_version") != "4" or lock.get("apm_version") != "0.39.1"
        or not isinstance(lock.get("manifest_targets"), list) or not lock["manifest_targets"]
        or any(target not in ("claude", "codex") for target in lock["manifest_targets"])):
        raise KCEError("UNSUPPORTED", "未验证此 APM 版本或目标")
    if set(lock) - {"lockfile_version", "apm_version", "manifest_targets", "dependencies", "deployments", "generated_at"}:
        raise KCEError("UNSUPPORTED", "原生锁含未验证的部署分支")
    dependencies = lock.get("dependencies")
    if not isinstance(dependencies, list) or not dependencies:
        raise KCEError("INVALID_ARGUMENT", "缺少已锁定 APM 依赖")
    recorded, declared, owners = {}, set(), {}
    for dependency in dependencies:
        if not isinstance(dependency, dict) or not isinstance(dependency.get("deployed_file_hashes"), dict):
            raise KCEError("INVALID_ARGUMENT", "APM 缺少文件 hash")
        if set(dependency) - {"repo_url", "name", "version", "package_type", "deployed_files", "deployed_file_hashes", "source", "local_path", "content_hash"}:
            raise KCEError("UNSUPPORTED", "APM 依赖含未验证分支")
        if dependency.get("source") != "local" or not isinstance(dependency.get("local_path"), str) or not dependency["local_path"]:
            raise KCEError("UNSUPPORTED", "当前审计只认证本地合成包")
        paths = dependency.get("deployed_files")
        if not isinstance(paths, list) or any(not isinstance(name, str) for name in paths) or len(paths) != len(set(paths)):
            raise KCEError("INVALID_ARGUMENT", "APM 文件所有权清单无效")
        if set(paths) & declared or not set(dependency["deployed_file_hashes"]).issubset(paths):
            raise KCEError("CONFLICT", "APM 文件所有权重叠或遗漏")
        declared.update(paths)
        owners.update({name: dependency["local_path"] for name in paths})
        for name, digest in dependency["deployed_file_hashes"].items():
            if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or name in recorded:
                raise KCEError("CONFLICT", "APM 文件 hash 无效或所有权重复")
            recorded[name] = digest[7:]
    if lock.get("local_deployed_file_hashes") or recorded != expected_files:
        raise KCEError("CONFLICT", "APM 生成物集合与审核清单不一致")
    roots = set()
    allowed_dirs = set()
    for name, digest in expected_files.items():
        if (not isinstance(name, str) or not re.fullmatch(r"\.(?:agents|claude)/skills/[a-z0-9]+(?:-[a-z0-9]+)*/[^\\]+", name)
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise KCEError("FORBIDDEN", "APM 生成路径不在 Skill 所有权范围")
        path = resolve_within(root, name)
        parts = Path(name).parts
        owned_root = root.joinpath(*parts[:3])
        if not path.is_relative_to(owned_root):
            raise KCEError("FORBIDDEN", "APM 生成路径越界")
        roots.add(owned_root)
        parent = Path(name).parent
        while len(parent.parts) >= 3:
            allowed_dirs.add(parent.as_posix())
            parent = parent.parent
    if not set(expected_files).issubset(declared) or declared - set(expected_files) - allowed_dirs:
        raise KCEError("CONFLICT", "APM 存在未审文件部署行")
    deployments = lock.get("deployments")
    if not isinstance(deployments, list):
        raise KCEError("INVALID_ARGUMENT", "APM 缺少原生部署记录")
    observed = set()
    for deployment in deployments:
        if not isinstance(deployment, dict) or set(deployment) != {"kind", "target", "value", "runtime", "scope", "owners", "active_owner", "content_hash"}:
            raise KCEError("UNSUPPORTED", "未验证的原生部署记录")
        name = deployment["value"]
        if not isinstance(name, str) or name not in declared or name in observed:
            raise KCEError("CONFLICT", "APM 部署记录额外、重复或无所有权")
        target = "codex" if name.startswith(".agents/") else "claude"
        expected_hash = "sha256:" + expected_files[name] if name in expected_files else None
        if (deployment["kind"] != "project-relative" or deployment["scope"] != "project" or deployment["runtime"] is not None
            or deployment["target"] != target or target not in lock["manifest_targets"]
            or deployment["content_hash"] != expected_hash or deployment["owners"] != [owners[name]]
            or deployment["active_owner"] != owners[name]):
            raise KCEError("CONFLICT", "APM 部署目标、hash 或所有权不一致")
        if name not in expected_files and not resolve_within(root, name).is_dir():
            raise KCEError("CONFLICT", "APM 无 hash 行必须是受控目录")
        observed.add(name)
    if observed != declared:
        raise KCEError("CONFLICT", "APM 部署记录缺失")
    actual = {}
    for owned_root in sorted(roots):
        directory, files = _files(owned_root, ignore_root_git=False)
        if "SKILL.md" not in files:
            raise KCEError("CONFLICT", "APM Skill 正文缺失")
        for name, data in files.items():
            actual[(directory / name).relative_to(root).as_posix()] = hashlib.sha256(data).hexdigest()
    if actual != expected_files:
        raise KCEError("CONFLICT", "APM 生成物漂移或含未审资源")
    lock_bytes()
    return dict(apm_version="0.39.1", lockfile_version="4", lock_sha256=expected_lock_sha256,
        verified_files=dict(sorted(actual.items())), scope="read-only-audit-not-client-certification")
