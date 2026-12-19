"""只读能力目录；可信调用者固定单域根和已审内容快照，不安装或执行。"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re

from .deployment import resolve_within
from .errors import KCEError
from .validation import parse_yaml, validate_schema
from ._compat import is_junction

SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
DEPENDENCY = re.compile(r"([a-z][a-z0-9]*(?:[.-][a-z0-9]+)+)@(" + SEMVER + r")")


def _files(root, *, ignore_root_git=True):
    root = Path(root).absolute()
    for part in [root, *root.parents]:
        if part.is_symlink() or is_junction(part):
            raise KCEError("FORBIDDEN", "能力根不得使用链接")
    if not root.is_dir():
        raise KCEError("UNAVAILABLE", "能力根不可用")
    files = {}
    try:
        def fail(_):
            raise KCEError("UNAVAILABLE", "能力目录不可读")
        for directory, dirs, names in os.walk(root, followlinks=False, onerror=fail):
            for name in dirs + names:
                path = Path(directory) / name
                if path.is_symlink() or is_junction(path):
                    raise KCEError("FORBIDDEN", "能力树不得使用链接")
            # Git 是权威仓库的元数据，不属于能力内容；不读取对象或凭据。
            dirs[:] = sorted(name for name in dirs if not (ignore_root_git and Path(directory) == root and name == ".git"))
            for name in sorted(names):
                path = Path(directory) / name
                if not path.is_file() or path.stat().st_size > 1024 * 1024 or len(files) >= 10000:
                    raise KCEError("INVALID_ARGUMENT", "能力文件类型或大小超限")
                files[path.relative_to(root).as_posix()] = path.read_bytes()
    except (OSError, ValueError):
        raise KCEError("UNAVAILABLE", "能力树不可读") from None
    return root, files


def _snapshot(files):
    entries = [(name, hashlib.sha256(data).hexdigest()) for name, data in sorted(files.items())]
    return hashlib.sha256(json.dumps(entries, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def capability_snapshot(root: Path) -> str:
    """内容指纹，不是 Git commit，也不表示审核已通过。"""
    return _snapshot(_files(root)[1])


def _text(data):
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise KCEError("INVALID_ARGUMENT", "能力文本必须为 UTF-8") from None


def _skill_metadata(data):
    lines = _text(data).splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise KCEError("INVALID_ARGUMENT", "Skill 缺少 frontmatter")
    metadata = parse_yaml("\n".join(lines[1:lines.index("---", 1)]))
    if not isinstance(metadata, dict):
        raise KCEError("INVALID_ARGUMENT", "Skill frontmatter 无效")
    return metadata


def _permissions(permissions):
    if (not isinstance(permissions, dict) or set(permissions) != {"filesystem", "network", "database"}
        or permissions["filesystem"] not in ("none", "read", "write")
        or type(permissions["network"]) is not bool
        or permissions["database"] not in ("none", "read-only", "write")):
        raise KCEError("INVALID_ARGUMENT", "权限策略无效")


def build_registry(root: Path, *, domain_id: str, expected_snapshot: str):
    """从受保护、已核证的源快照编译；信任参数不得取自模型或 manifest。"""
    if not isinstance(domain_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", domain_id):
        raise KCEError("INVALID_ARGUMENT", "能力域无效")
    if not isinstance(expected_snapshot, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_snapshot):
        raise KCEError("INVALID_ARGUMENT", "需要精确能力内容快照")
    root, files = _files(root)
    if _snapshot(files) != expected_snapshot:
        raise KCEError("CONFLICT", "能力源快照已变化")
    entries, skills = {}, {}
    for name, data in sorted(files.items()):
        if Path(name).name != "capability.yaml":
            continue
        manifest = parse_yaml(_text(data))
        validate_schema(manifest, "capability.schema.json")
        if manifest["kind"] != "skill":
            raise KCEError("UNSUPPORTED", "当前目录只支持 Skill 清单")
        identifier = manifest["id"]
        if identifier in entries:
            raise KCEError("CONFLICT", "能力 ID 重复")
        parent = Path(name).parent
        skill_path = (parent / "SKILL.md").as_posix()
        if skill_path not in files:
            raise KCEError("UNAVAILABLE", "能力正文缺失")
        body = files[skill_path]
        if hashlib.sha256(body).hexdigest() != manifest["content_sha256"]:
            raise KCEError("CONFLICT", "能力正文 hash 不符")
        metadata = _skill_metadata(body)
        if metadata.get("name") != parent.name or metadata.get("version") != manifest["version"] or manifest["name"] != parent.name:
            raise KCEError("CONFLICT", "能力 name/version 与 Skill 不一致")
        if not isinstance(metadata.get("description"), str) or not metadata["description"].strip():
            raise KCEError("INVALID_ARGUMENT", "Skill 缺少描述")
        for relative, digest in manifest["resources"].items():
            path = resolve_within(root / parent, relative)
            resource = path.relative_to(root).as_posix()
            if resource not in files:
                raise KCEError("UNAVAILABLE", "能力资源缺失")
            if hashlib.sha256(files[resource]).hexdigest() != digest:
                raise KCEError("CONFLICT", "能力资源 hash 不符")
        entries[identifier], skills[identifier] = manifest, skill_path
    if not entries:
        raise KCEError("INVALID_ARGUMENT", "能力目录为空")
    graph = {}
    for identifier, manifest in entries.items():
        dependencies = []
        seen = set()
        for key in ("required_dependencies", "optional_dependencies"):
            for reference in manifest[key]:
                match = DEPENDENCY.fullmatch(reference)
                if match is None:
                    raise KCEError("INVALID_ARGUMENT", "能力依赖必须固定精确版本")
                dep_id, version = match.groups()
                if dep_id in seen:
                    raise KCEError("CONFLICT", "能力依赖重复或版本冲突")
                seen.add(dep_id)
                dep = entries.get(dep_id)
                if dep is None and key == "optional_dependencies":
                    continue
                if dep is None or dep["version"] != version:
                    raise KCEError("CONFLICT", "能力依赖缺失或版本不兼容")
                dependencies.append(dep_id)
        graph[identifier] = dependencies
    # Kahn 检查避免恶意长依赖链触发 Python 递归栈溢出。
    remaining = {key: set(value) for key, value in graph.items()}
    while remaining:
        leaves = {key for key, value in remaining.items() if not value}
        if not leaves:
            raise KCEError("CONFLICT", "能力依赖有环")
        remaining = {key: value - leaves for key, value in remaining.items() if key not in leaves}
    if capability_snapshot(root) != expected_snapshot:
        raise KCEError("CONFLICT", "编译期间能力源变化")
    required_graph = {identifier: [DEPENDENCY.fullmatch(reference).group(1) for reference in manifest["required_dependencies"]]
        for identifier, manifest in entries.items()}
    return CapabilityRegistry(root, domain_id, expected_snapshot, entries, skills, required_graph)


class CapabilityRegistry:
    """内部只读 API；返回正文不代表执行授权或 OS 权限落实。"""

    def __init__(self, root, domain_id, snapshot, entries, skills, graph):
        self._root, self._domain_id, self._snapshot = root, domain_id, snapshot
        self._entries, self._skills, self._graph = deepcopy(entries), dict(skills), deepcopy(graph)

    def _current(self):
        root, files = _files(self._root)
        if _snapshot(files) != self._snapshot:
            raise KCEError("CONFLICT", "能力源已漂移；需重新审核快照")
        return files

    def catalog(self):
        self._current()
        result = dict(domain_id=self._domain_id, source_kind="content-snapshot-not-git-commit",
            source_sha256=self._snapshot, capabilities=deepcopy(list(self._entries.values())))
        self._current()
        return result

    def read_skill(self, identifier, version, *, allowed_permissions):
        if not isinstance(identifier, str) or not identifier or not isinstance(version, str) or not version:
            raise KCEError("INVALID_ARGUMENT", "需要能力 ID 和精确版本")
        _permissions(allowed_permissions)
        files = self._current()
        manifest = self._entries.get(identifier)
        if manifest is None or manifest["version"] != version:
            raise KCEError("NOT_FOUND", "固定版本能力不存在")
        pending, seen = [identifier], set()
        for_id = {"filesystem": ("none", "read", "write"), "database": ("none", "read-only", "write")}
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            entry = self._entries[current]
            if entry["status"] != "stable":
                raise KCEError("APPROVAL_REQUIRED", "能力或依赖未发布为 stable")
            required = entry["permissions"]
            if (required["network"] and not allowed_permissions["network"] or any(
                levels.index(required[key]) > levels.index(allowed_permissions[key]) for key, levels in for_id.items())):
                raise KCEError("FORBIDDEN", "能力或依赖超出权限策略")
            pending.extend(self._graph[current])
        result = dict(id=identifier, version=version, domain_id=self._domain_id, source_sha256=self._snapshot,
            content_sha256=manifest["content_sha256"], content=_text(files[self._skills[identifier]]))
        self._current()
        return result
