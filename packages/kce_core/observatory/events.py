"""严格 wire 校验；只供受信生产者使用，不是自由文本日志接口。"""
from copy import deepcopy
from datetime import datetime, timezone
import re

from ..errors import KCEError
from ..validation import validate_schema

FIELDS = ("event_id", "request_id", "domain", "harness", "event_type", "asset_kind", "asset_id", "revision",
          "occurred_at", "evidence_kind", "result_code", "latency_ms", "tokens_in", "tokens_out", "work_ref")
NULLABLE = ("asset_id", "revision", "latency_ms", "tokens_in", "tokens_out", "work_ref")
RESULT_CODES = {"ok", "failed", "unknown", "useful", "not_useful", "incorrect", "unavailable", "denied",
                "conflict", "cancelled", "timeout", "stale_index", "budget_exceeded", "revoked"}


def utc_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise KCEError("INVALID_ARGUMENT", "事件时间必须为带时区的 ISO8601") from None


def validate_event(event, domain_id: str) -> dict:
    return _validate_event(event, domain_id, lambda value: validate_schema(value, "event.schema.json"))


def _validate_event(event, domain_id: str, check_schema) -> dict:
    """仅受信批次可传入固定结构校验器；非模型接口。"""
    if not isinstance(event, dict):
        raise KCEError("INVALID_ARGUMENT", "事件必须为对象")
    check_schema(event)
    if event["domain"] != domain_id:
        raise KCEError("FORBIDDEN", "事件不属于当前域")
    result = deepcopy(event)
    for field in NULLABLE:
        result.setdefault(field, None)
    for field in ("latency_ms", "tokens_in", "tokens_out"):
        value = result[field]
        if value is not None and (type(value) is not int or value > 2**63 - 1):
            raise KCEError("INVALID_ARGUMENT", "事件计量必须为可存储的非负整数或 null")
    for field in ("event_id", "request_id", "domain", "harness", "asset_id", "revision"):
        value = result[field]
        if value is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]*", value):
            raise KCEError("INVALID_ARGUMENT", "事件仅接受受信非敏感标识")
    if result["work_ref"] is not None and not re.fullmatch(r"work-[0-9a-f]{32}", result["work_ref"]):
        raise KCEError("INVALID_ARGUMENT", "工作引用必须为不含正文的 opaque 标识")
    if result["result_code"] not in RESULT_CODES:
        raise KCEError("INVALID_ARGUMENT", "结果只能使用受控枚举")
    kind = result["event_type"].split(".")[0]
    expected = kind if kind in {"knowledge", "capability"} else "system"
    if result["asset_kind"] != expected:
        raise KCEError("INVALID_ARGUMENT", "事件与资产类型不一致")
    asset_event = kind in {"knowledge", "capability"} and result["event_type"] not in {"knowledge.searched", "knowledge.missed"}
    if asset_event and (not result["asset_id"] or not result["revision"]):
        raise KCEError("INVALID_ARGUMENT", "资产事件必须提供 ID 与版本")
    if not asset_event and (result["asset_id"] is not None or result["revision"] is not None):
        raise KCEError("INVALID_ARGUMENT", "请求级事件不携带资产")
    result["occurred_at"] = utc_timestamp(result["occurred_at"])
    return result
