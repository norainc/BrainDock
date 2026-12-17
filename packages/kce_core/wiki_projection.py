import hashlib
import json
import math

from .errors import KCEError


MAX_PROJECTION_BYTES = 2 * 1024 * 1024


def _json_safe(value):
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if type(value) is list:
        return all(_json_safe(item) for item in value)
    if type(value) is dict:
        return all(type(key) is str and _json_safe(item) for key, item in value.items())
    return False


def encode_projection(projection):
    try:
        if type(projection) is not dict or not _json_safe(projection):
            return None
        raw = json.dumps(projection, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
        return raw if len(raw) <= MAX_PROJECTION_BYTES else None
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        return None


def _decode_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError()
            result[key] = value
        return result

    try:
        if type(raw) is not bytes or len(raw) > MAX_PROJECTION_BYTES:
            return None
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        return value if type(value) is dict and encode_projection(value) is not None else None
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def _validate_projection(value):
    try:
        if (type(value) is not dict or set(value) != {"version", "quick", "terms", "detail_only_terms"}
                or type(value["version"]) is not int or value["version"] != 1
                or (value["quick"] is not None and type(value["quick"]) is not str)):
            return None
        for key in ("terms", "detail_only_terms"):
            items = value[key]
            if (type(items) is not list or any(type(item) is not str or not item for item in items)
                    or items != sorted(set(items))):
                return None
        if not set(value["detail_only_terms"]).issubset(value["terms"]):
            return None
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return None


def decode_projection(raw):
    return _validate_projection(_decode_json(raw))


def verify_published_projection(raw: bytes, *, checksum: str, binding: dict) -> dict | None:
    if (type(raw) is not bytes or len(raw) > MAX_PROJECTION_BYTES
            or type(checksum) is not str or hashlib.sha256(raw).hexdigest() != checksum):
        return None
    value = _decode_json(raw)
    if value is None or set(value) != {"binding", "projection"}:
        return None
    expected = encode_projection(binding)
    if expected is None or encode_projection(value["binding"]) != expected:
        return None
    return _validate_projection(value["projection"])


def compile_projection(*, metadata, body, split_sections, terms):
    try:
        sections = split_sections(body)
    except KCEError:
        return None
    quick = sections.get("quick")
    if quick is not None and not quick.strip():
        quick = None
    title = metadata["title"]
    all_terms = terms(title + " " + body)
    visible_terms = terms(title + " " + (quick or ""))
    deep_terms = terms(sections.get("detail", "") + " " + sections.get("evidence", ""))
    projection = dict(version=1, quick=quick, terms=sorted(all_terms),
                      detail_only_terms=sorted(deep_terms - visible_terms))
    raw = encode_projection(projection)
    return decode_projection(raw) if raw is not None else None
