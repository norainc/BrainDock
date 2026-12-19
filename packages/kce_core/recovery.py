"""受信运维的明文恢复暂存；不加密、不联网、不恢复批准，不向模型暴露。"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from .errors import KCEError
from .observatory.events import FIELDS, validate_event
from .observatory.store import APP_ID, EventStore
from .publication.authority import PublicationAuthority
from .publication.io import checked, write_new, writer_lock
from ._compat import is_junction

FILE_LIMIT = 8 * 1024 * 1024
TOTAL_LIMIT = 128 * 1024 * 1024
COUNT_LIMIT = 4096
CONTROLS = (".knowledge/review-policy.json", ".knowledge/publications.json")
FORMAL = {"wiki", "memory", "sources", "experience", "principles", "inbox"}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _root(path):
    path = Path(path).absolute()
    if any(part.is_symlink() or is_junction(part) for part in (path, *path.parents)):
        raise KCEError("FORBIDDEN", "恢复路径不允许链接")
    return path.resolve()


def _read(path):
    try:
        with path.open("rb") as file:
            raw = file.read(FILE_LIMIT + 1)
        if len(raw) > FILE_LIMIT:
            raise KCEError("BUDGET_EXCEEDED", "恢复文件超过预算")
        return raw
    except OSError:
        raise KCEError("UNAVAILABLE", "恢复文件不可用；保留现场") from None


def _name(name):
    if not isinstance(name, str) or "\\" in name or any(part in {"", ".", ".."} for part in name.split("/")):
        raise KCEError("FORBIDDEN", "恢复文件名无效")
    # 复用跨平台路径、设备名和 ADS 检查。
    checked(Path.cwd(), name)
    return name


def _allowed(name):
    _name(name)
    parts = name.split("/")
    if name in {"events/observatory.sqlite3", *("knowledge/" + item for item in CONTROLS)}:
        return
    if len(parts) < 2 or any(part.startswith(".") for part in parts):
        raise KCEError("FORBIDDEN", "恢复文件不在显式支持范围")
    if parts[0] == "knowledge" and len(parts) >= 3 and parts[1] in FORMAL and name.endswith(".md"):
        return
    if parts[0] == "capability" and Path(name).suffix in {".md", ".yaml", ".json"}:
        return
    raise KCEError("FORBIDDEN", "恢复文件不在显式支持范围")


def _tree(root):
    result = set()
    nodes = 0
    def fail(error):
        raise error
    try:
        for directory, directories, files in os.walk(root, followlinks=False, onerror=fail):
            for name in directories + files:
                path = Path(directory) / name
                nodes += 1
                if nodes > COUNT_LIMIT * 4 or len(path.relative_to(root).parts) > 32:
                    raise KCEError("BUDGET_EXCEEDED", "恢复目录扫描超过预算")
                _root(path)
                if path.is_file():
                    result.add(path.relative_to(root).as_posix())
        return result
    except OSError:
        raise KCEError("UNAVAILABLE", "恢复目录无法完整检查") from None


def _event_check(root, domain):
    # backup API 产生的独立快照无待合并WAL。immutable只读检查不生成sidecar。
    connection = None
    try:
        path = checked(root, "observatory.sqlite3")
        connection = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        if (connection.execute("PRAGMA application_id").fetchone()[0] != APP_ID
                or connection.execute("PRAGMA user_version").fetchone()[0] != 1
                or connection.execute("SELECT version FROM schema_version").fetchall() != [(1,)]):
            raise KCEError("UNSUPPORTED", "事件恢复格式未验证")
        if connection.execute("SELECT domain_id FROM deployment WHERE singleton=1").fetchone() != (domain,):
            raise KCEError("FORBIDDEN", "恢复事件不属于当前域")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise KCEError("UNAVAILABLE", "事件恢复完整性检查失败")
        count = 0
        for row in connection.execute("SELECT " + ",".join(FIELDS) + " FROM event_log"):
            validate_event(dict(zip(FIELDS, row)), domain)
            count += 1
        return count
    except sqlite3.Error:
        raise KCEError("UNAVAILABLE", "恢复事件库不可用") from None
    finally:
        if connection is not None:
            connection.close()


def create_snapshot(store, relative, *, knowledge_root, capability_root, knowledge_files, capability_files):
    """只暂存受信部署者显式选定文件；调用者须冻结其他写者并安排外部加密。"""
    if not isinstance(store, EventStore):
        raise KCEError("INVALID_ARGUMENT", "需要受信单域事件库")
    vault, capability, runtime = map(_root, (knowledge_root, capability_root, store.root))
    roots = (vault, capability, runtime)
    if any(a.is_relative_to(b) or b.is_relative_to(a) for i, a in enumerate(roots) for b in roots[i + 1:]):
        raise KCEError("FORBIDDEN", "恢复源根必须独立")
    target = checked(runtime, _name(relative))
    _root(target)
    selected = {}
    for prefix, root, names in (("knowledge", vault, knowledge_files), ("capability", capability, capability_files)):
        if not isinstance(names, (list, tuple)) or not names:
            raise KCEError("INVALID_ARGUMENT", "恢复须显式选择知识与能力文件")
        for name in names:
            key = prefix + "/" + _name(name)
            _allowed(key)
            if prefix == "knowledge" and name.startswith(".knowledge/"):
                raise KCEError("FORBIDDEN", "批准收据由服务固定选择")
            selected[key] = checked(root, name)
    selected.update({"knowledge/" + name: checked(vault, name) for name in CONTROLS})
    if len(selected) > COUNT_LIMIT - 1 or len({name.casefold() for name in selected}) != len(selected):
        raise KCEError("INVALID_ARGUMENT", "恢复文件集合无效")
    started = time.monotonic()
    try:
        with writer_lock(vault):
            authority = PublicationAuthority(vault, store.domain_id)
            authority._state()
            before, size = {}, 0
            for name, path in selected.items():
                content = _read(path)
                size += len(content)
                if size > TOTAL_LIMIT - FILE_LIMIT:
                    raise KCEError("BUDGET_EXCEEDED", "恢复快照超过预算")
                before[name] = content
            target.mkdir(parents=True, mode=0o700)  # 必须不存在；失败不清理现场。
            for name, raw in before.items():
                destination = checked(target, name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                write_new(destination, raw, mode=0o600)
            (target / "events").mkdir()
            database = store.backup(relative + "/events/observatory.sqlite3")
            _event_check(database.parent, store.domain_id)
            before["events/observatory.sqlite3"] = _read(database)
            if any(_read(path) != before[name] for name, path in selected.items()):
                raise KCEError("CONFLICT", "快照期间源变化；保留未完成快照")
            files = {}
            for name, raw in before.items():
                item = dict(sha256=_digest(raw), size=len(raw))
                if name.endswith(".md"):
                    try:
                        raw.decode("utf-8")
                    except UnicodeError:
                        raise KCEError("INVALID_ARGUMENT", "Markdown 不是 UTF-8") from None
                    item["canonical_lf_sha256"] = _digest(raw.replace(b"\r\n", b"\n"))
                files[name] = item
            manifest = dict(version=1, kind="plaintext-recovery-staging", domain_id=store.domain_id,
                created_at=datetime.now(timezone.utc).isoformat(), git_revision=None, files=files)
            raw = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
            write_new(target / "manifest.json", raw, mode=0o600)
            return dict(state="staged", manifest_sha256=_digest(raw), elapsed_seconds=time.monotonic() - started,
                        encrypted=False, git_revision=None)
    except FileExistsError:
        raise KCEError("CONFLICT", "恢复暂存目标已存在；禁止覆盖") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "恢复暂存失败；保留现场") from None


def restore_snapshot(snapshot, destination, *, domain_id, manifest_sha256):
    """固定受信清单SHA；先完整验证再写全新目录，收据永不安装到批准控制区。"""
    started = time.monotonic()
    snapshot, destination = map(_root, (snapshot, destination))
    if (not snapshot.is_dir() or destination.is_relative_to(snapshot) or snapshot.is_relative_to(destination)):
        raise KCEError("FORBIDDEN", "恢复目录必须独立")
    if destination.exists():
        raise KCEError("CONFLICT", "恢复目标已存在；禁止覆盖")
    if not isinstance(manifest_sha256, str) or not re.fullmatch("[0-9a-f]{64}", manifest_sha256):
        raise KCEError("INVALID_ARGUMENT", "需要外部受信清单 SHA256")
    raw = _read(checked(snapshot, "manifest.json"))
    if _digest(raw) != manifest_sha256:
        raise KCEError("CONFLICT", "恢复清单与受信SHA不一致")
    def unique(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError()
            value[key] = item
        return value
    try:
        manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError):
        raise KCEError("INVALID_ARGUMENT", "恢复清单不可解析") from None
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "kind", "domain_id", "created_at", "git_revision", "files"}
            or type(manifest["version"]) is not int or manifest["version"] != 1
            or manifest["kind"] != "plaintext-recovery-staging" or manifest["git_revision"] is not None):
        raise KCEError("UNSUPPORTED", "恢复清单格式未验证")
    if manifest["domain_id"] != domain_id:
        raise KCEError("FORBIDDEN", "恢复快照不属于当前域")
    files = manifest["files"]
    if not isinstance(files, dict) or not 4 <= len(files) <= COUNT_LIMIT or len({name.casefold() for name in files}) != len(files):
        raise KCEError("INVALID_ARGUMENT", "恢复清单文件集合无效")
    required = {"events/observatory.sqlite3", *("knowledge/" + name for name in CONTROLS)}
    if not required.issubset(files) or _tree(snapshot) != set(files) | {"manifest.json"}:
        raise KCEError("CONFLICT", "恢复文件集合缺失或存在额外文件")
    payload = {}
    for name, item in files.items():
        _allowed(name)
        expected_keys = {"sha256", "size", "canonical_lf_sha256"} if name.endswith(".md") else {"sha256", "size"}
        if not isinstance(item, dict) or set(item) != expected_keys or type(item["size"]) is not int:
            raise KCEError("INVALID_ARGUMENT", "恢复文件清单无效")
        content = _read(checked(snapshot, name))
        if len(content) != item["size"] or _digest(content) != item["sha256"]:
            raise KCEError("CONFLICT", "恢复文件hash或长度不一致")
        if name.endswith(".md") and _digest(content.replace(b"\r\n", b"\n")) != item["canonical_lf_sha256"]:
            raise KCEError("CONFLICT", "恢复规范LF hash不一致")
        payload[name] = content
        if sum(map(len, payload.values())) > TOTAL_LIMIT:
            raise KCEError("BUDGET_EXCEEDED", "恢复内容超过预算")
    # 只读验证源SQLite；不接触BM内部DB。恢复库写入后再检查一次。
    count = _event_check(snapshot / "events", domain_id)
    try:
        destination.mkdir(mode=0o700)
        for name, content in payload.items():
            relative = "audit/" + name.removeprefix("knowledge/") if name.startswith("knowledge/.knowledge/") else name
            path = checked(destination, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_new(path, content, mode=0o600)
        expected_targets = {("audit/" + name.removeprefix("knowledge/") if name.startswith("knowledge/.knowledge/") else name): content
                            for name, content in payload.items()}
        if _event_check(destination / "events", domain_id) != count:
            raise KCEError("CONFLICT", "恢复事件数量变化")
        if (_tree(snapshot) != set(files) | {"manifest.json"}
                or any(_read(checked(snapshot, name)) != content for name, content in payload.items())
                or _read(snapshot / "manifest.json") != raw):
            raise KCEError("CONFLICT", "恢复期间快照变化；保持隔离")
        _root(destination)
        if (_tree(destination) != set(expected_targets)
                or any(_read(checked(destination, name)) != content for name, content in expected_targets.items())):
            raise KCEError("CONFLICT", "恢复目标内容变化；保持隔离")
        result = dict(state="quarantined", domain_id=domain_id, manifest_sha256=manifest_sha256,
            approval_restored=False, index_state="not_rebuilt", event_integrity="ok", event_count=count,
            elapsed_seconds=time.monotonic() - started, encrypted=False, git_revision=None)
        write_new(destination / "recovery.json", (json.dumps(result, sort_keys=True) + "\n").encode(), mode=0o600)
        return result
    except FileExistsError:
        raise KCEError("CONFLICT", "恢复目标竞争出现；保留双方") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "恢复未确认完成；保留隔离目录") from None
