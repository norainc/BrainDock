"""只读 canonical 校验；角色只由受信本地调用者传入。"""
from copy import deepcopy
from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
from threading import RLock

from jsonschema import Draft202012Validator, FormatChecker
import yaml

from ._compat import resource_path
from .errors import KCEError

SPEC_ROOT = resource_path("specs")
_SCHEMA_SUCCESSES = OrderedDict()
_EVENT_SCHEMA_SUCCESSES = OrderedDict()
_EVENT_BLOCK_SUCCESSES = OrderedDict()
_PUBLICATION_BYTES_SUCCESSES = OrderedDict()
_SCHEMA_LOCK = RLock()


def _plain_json(value):
    stack, seen = [value], set()
    while stack:
        item = stack.pop()
        kind = type(item)
        if kind in (dict, list):
            if id(item) in seen or len(seen) >= 100000:
                return False
            seen.add(id(item))
            if kind is dict:
                if any(type(key) is not str for key in item):
                    return False
                stack.extend(item.values())
            else:
                stack.extend(item)
        elif kind not in (str, int, float, bool, type(None)) or (kind is float and not math.isfinite(item)):
            return False
    return True


def _internal_refs(schema):
    stack = [schema]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if any(key in item and (not isinstance(item[key], str) or not item[key].startswith("#"))
                   for key in ("$ref", "$dynamicRef", "$recursiveRef")):
                return False
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return True


class StrictLoader(yaml.SafeLoader):
    """拒绝重复键和隐式日期类型，日期交给 canonical Schema 检查。"""


StrictLoader.yaml_implicit_resolvers = {
    key: [(tag, pattern) for tag, pattern in values
          if tag != "tag:yaml.org,2002:timestamp"]
    for key, values in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise KCEError("INVALID_ARGUMENT", "YAML 键必须为唯一字符串")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def parse_yaml(text: str):
    try:
        return yaml.load(text, Loader=StrictLoader)
    except (yaml.YAMLError, ValueError, RecursionError):
        raise KCEError("INVALID_ARGUMENT", "YAML 格式无效") from None


def read_text(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError, ValueError):
        raise KCEError("UNAVAILABLE", "无法读取本地文件") from None


def _schema_source(path):
    try:
        return Path(path).read_bytes()
    except (OSError, ValueError):
        raise KCEError("UNAVAILABLE", "无法读取本地Schema") from None


def _schema_check(name, *, pending=None):
    schema_raw = _schema_source(SPEC_ROOT / name)
    try:
        schema = json.loads(schema_raw.decode("utf-8"))
    except (TypeError, RecursionError, ValueError, UnicodeError):
        raise KCEError("INVALID_ARGUMENT", "数据结构无效") from None
    cache, limit = None, 0
    if name == "publication-state.schema.json":
        cache, limit = _SCHEMA_SUCCESSES, 32
    elif name == "event.schema.json":
        cache, limit = _EVENT_SCHEMA_SUCCESSES, 1024
    if cache is not None and not _internal_refs(schema):
        cache = None
    digest = hashlib.sha256(schema_raw).hexdigest()
    def check(value):
        _validate_loaded_schema(value, schema, digest, cache, limit, pending=pending)
    return schema_raw, check


def _validate_loaded_schema(value, schema, digest, cache, limit, *, pending=None):
    try:
        key, checked_value = None, value
        if cache is not None and _plain_json(value):
            serialized = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
            key = (digest, hashlib.sha256(serialized.encode("ascii")).hexdigest())
            with _SCHEMA_LOCK:
                if key in cache:
                    cache.move_to_end(key)
                    return
            # 校验与key绑定同一不可变JSON快照，不能缓存调用者的可变对象。
            checked_value = json.loads(serialized)
        errors = Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(checked_value)
        if next(errors, None) is not None:
            raise KCEError("INVALID_ARGUMENT", "数据不符合 Schema")
        if key is not None:
            with _SCHEMA_LOCK:
                destination = pending if pending is not None else cache
                destination[key] = None
                destination.move_to_end(key)
                while len(destination) > limit:
                    destination.popitem(last=False)
        # 只保留结构校验成功的两个摘要；权限、策略、路径、正文仍由调用方实时复核。
    except (TypeError, RecursionError, ValueError):
        raise KCEError("INVALID_ARGUMENT", "数据结构无效") from None


def validate_schema(value, name: str):
    _schema_check(name)[1](value)


def publication_schema_digest():
    """只读当前批准Schema原始字节摘要；不复用结构或权限结论。"""
    return hashlib.sha256(_schema_source(SPEC_ROOT / 'publication-state.schema.json')).hexdigest()


def validated_publication_json(raw):
    """同一份受信有界原始字节的新严格对象；只缓存数据/Schema摘要证明。"""
    if type(raw) is not bytes or len(raw) > 8 * 1024 * 1024:
        raise KCEError("INVALID_ARGUMENT", "批准控制字节无效或超过预算")
    data_sha = hashlib.sha256(raw).hexdigest()
    with _SCHEMA_LOCK:
        strict_proven = any(key[1] == data_sha for key in _PUBLICATION_BYTES_SUCCESSES)
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def invalid_constant(_):
        raise ValueError("nonfinite JSON number")
    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("nonfinite JSON number")
        return number
    try:
        # 相同原始SHA已证明严格语法；仍从当前字节创建新对象，不缓存对象或授权。
        value = (json.loads(raw.decode("utf-8")) if strict_proven else
                 json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                            parse_constant=invalid_constant, parse_float=finite_float))
        if type(value) is not dict:
            raise ValueError("object required")
    except (TypeError, RecursionError, ValueError, UnicodeError):
        raise KCEError("UNAVAILABLE", "批准元数据不可用，禁止自动修复") from None
    if value.get("version") != 1:
        raise KCEError("UNSUPPORTED", "批准权威版本未验证")
    try:
        schema_raw = _schema_source(SPEC_ROOT / "publication-state.schema.json")
        schema = json.loads(schema_raw.decode("utf-8"))
        if not _internal_refs(schema):
            raise KCEError("UNSUPPORTED", "批准Schema不允许外部引用")
        key = (hashlib.sha256(schema_raw).hexdigest(), data_sha)
        with _SCHEMA_LOCK:
            if key in _PUBLICATION_BYTES_SUCCESSES:
                _PUBLICATION_BYTES_SUCCESSES.move_to_end(key)
                return value, data_sha
        errors = Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value)
        if next(errors, None) is not None:
            raise KCEError("INVALID_ARGUMENT", "批准数据不符合Schema")
        with _SCHEMA_LOCK:
            _PUBLICATION_BYTES_SUCCESSES[key] = None
            _PUBLICATION_BYTES_SUCCESSES.move_to_end(key)
            while len(_PUBLICATION_BYTES_SUCCESSES) > 32:
                _PUBLICATION_BYTES_SUCCESSES.popitem(last=False)
        return value, data_sha
    except (TypeError, RecursionError, ValueError, UnicodeError):
        raise KCEError("INVALID_ARGUMENT", "批准JSON结构无效") from None


def _event_string_size(value, limit):
    if len(value) > limit:
        raise KCEError("INVALID_ARGUMENT", "事件字段超过结构预算")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise KCEError("INVALID_ARGUMENT", "事件字段不是有效UTF8") from None
    if size > limit:
        raise KCEError("INVALID_ARGUMENT", "事件字段超过结构预算")
    return size


class _EventSchemaCheck:
    def __init__(self, check, raw):
        self.check = check
        self.digest = hashlib.sha256(raw).hexdigest()
        self.cacheable = _internal_refs(json.loads(raw.decode("utf-8")))
        self.pending = OrderedDict()

    def __call__(self, value):
        self.check(value)

    def check_rows(self, rows):
        if type(rows) is not list:
            raise KCEError("INVALID_ARGUMENT", "事件批次必须为普通列表")
        frozen = []
        for offset in range(0, len(rows), 64):
            block = rows[offset:offset+64]
            if not _plain_json(block):
                raise KCEError("INVALID_ARGUMENT", "事件批次结构无效")
            size = 0
            for row in block:
                if type(row) is not dict or len(row) > 32:
                    raise KCEError("INVALID_ARGUMENT", "事件行结构无效")
                for key, value in row.items():
                    if type(value) not in (str, int, float, bool, type(None)):
                        raise KCEError("INVALID_ARGUMENT", "事件字段结构无效")
                    size += _event_string_size(key, 128) + (_event_string_size(value, 4096) if isinstance(value, str) else 0)
                    if size > 128 * 1024:
                        raise KCEError("INVALID_ARGUMENT", "事件块超过结构预算")
            try:
                serialized = json.dumps(block, sort_keys=True, separators=(",", ":"), allow_nan=False)
                if len(serialized) > 1024 * 1024:
                    raise ValueError()
                snapshot = json.loads(serialized)
            except (TypeError, ValueError, RecursionError):
                raise KCEError("INVALID_ARGUMENT", "事件块结构无效") from None
            key = (self.digest, hashlib.sha256(serialized.encode("ascii")).hexdigest())
            with _SCHEMA_LOCK:
                hit = self.cacheable and key in _EVENT_BLOCK_SUCCESSES
                if hit:
                    _EVENT_BLOCK_SUCCESSES.move_to_end(key)
            if not hit:
                for row in snapshot:
                    self.check(row)
                if self.cacheable:
                    self.pending[key] = None
                    self.pending.move_to_end(key)
                    while len(self.pending) > 64:
                        self.pending.popitem(last=False)
            frozen.extend(snapshot)
        return frozen


@contextmanager
def event_schema_batch():
    """受信事件读取批次的纯结构检查；结束前拒绝Schema文件变化。"""
    path = SPEC_ROOT / "event.schema.json"
    pending = OrderedDict()
    original, check = _schema_check("event.schema.json", pending=pending)
    batch = _EventSchemaCheck(check, original)
    try:
        yield batch
    finally:
        if _schema_source(path) != original:
            raise KCEError("UNAVAILABLE", "事件校验Schema在读取期间变化")
    # 顺序扫描期间不让新miss淘汰尚未访问的旧摘要；只在完整批次成功后合并。
    with _SCHEMA_LOCK:
        for key in pending:
            _EVENT_SCHEMA_SUCCESSES[key] = None
            _EVENT_SCHEMA_SUCCESSES.move_to_end(key)
        while len(_EVENT_SCHEMA_SUCCESSES) > 1024:
            _EVENT_SCHEMA_SUCCESSES.popitem(last=False)
        for key in batch.pending:
            _EVENT_BLOCK_SUCCESSES[key] = None
            _EVENT_BLOCK_SUCCESSES.move_to_end(key)
        while len(_EVENT_BLOCK_SUCCESSES) > 64:
            _EVENT_BLOCK_SUCCESSES.popitem(last=False)


def validate_knowledge(metadata) -> dict:
    if not isinstance(metadata, dict):
        raise KCEError("INVALID_ARGUMENT", "知识元数据必须为对象")
    canonical = deepcopy(metadata)
    for key, expected in (("permalink", str), ("embed", bool)):
        if key in canonical:
            value = canonical.pop(key)
            if type(value) is not expected or (expected is str and not value.strip()):
                raise KCEError("INVALID_ARGUMENT", "BM 扩展字段类型无效")
    if type(canonical.get("revision")) is not int:
        raise KCEError("INVALID_ARGUMENT", "revision 必须为整数")
    validate_schema(canonical, "knowledge.schema.json")
    return canonical


def validate_agent_draft(metadata) -> dict:
    canonical = validate_knowledge(metadata)
    if canonical["status"] != "draft":
        raise KCEError("FORBIDDEN", "Agent 只能提交草稿")
    if not canonical["sources"]:
        raise KCEError("INVALID_ARGUMENT", "草稿必须包含来源")
    return canonical


def validate_publication(metadata, *, actor: str, reviewer_id: str) -> dict:
    if actor not in ("reviewer", "admin"):
        raise KCEError("FORBIDDEN", "发布需要可信审核角色")
    canonical = validate_knowledge(metadata)
    if not isinstance(reviewer_id, str) or not reviewer_id.strip() or not canonical["sources"]:
        raise KCEError("INVALID_ARGUMENT", "发布需要审核者和来源")
    return canonical


def validate_knowledge_files(paths) -> list[dict]:
    notes, ids = [], set()
    for path in paths:
        lines = read_text(path).splitlines()
        if not lines or lines[0] != "---" or "---" not in lines[1:]:
            raise KCEError("INVALID_ARGUMENT", "缺少 Markdown frontmatter")
        end = lines.index("---", 1)
        canonical = validate_knowledge(parse_yaml("\n".join(lines[1:end])))
        if canonical["id"] in ids:
            raise KCEError("CONFLICT", "知识 ID 重复")
        ids.add(canonical["id"])
        notes.append(canonical)
    return notes
