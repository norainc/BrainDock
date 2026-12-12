"""从可信事件快照确定性计算派生热度；不保存索引。"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math

from ..errors import KCEError

HALF_LIFE_DAYS = 14
MAX_CONTRIBUTION = 3.0
NORMALIZER = math.log1p(20)


@dataclass(frozen=True)
class HeatValue:
    known: bool
    weighted_usage: float
    heat: float


class HeatService:
    """Uses one domain-bound EventStore; lookup keys are (asset_id, revision)."""

    def __init__(self, store, domain_id: str):
        if getattr(store, "domain_id", None) != domain_id:
            raise KCEError("FORBIDDEN", "热度事件库不属于当前域")
        self.store = store
        self.domain_id = domain_id

    def snapshot(self, as_of: datetime) -> dict[tuple[str, str], HeatValue]:
        if not isinstance(as_of, datetime) or as_of.tzinfo is None:
            raise KCEError("INVALID_ARGUMENT", "热度基准时间必须包含时区")
        as_of = as_of.astimezone(timezone.utc)
        start = (as_of - timedelta(days=3650)).isoformat(timespec="microseconds").replace("+00:00", "Z")
        end = (as_of + timedelta(days=3651)).isoformat(timespec="microseconds").replace("+00:00", "Z")
        rows = self.store.read_events(start, end)

        groups = {}
        for row in rows:
            if row.get("domain") != self.domain_id:
                raise KCEError("FORBIDDEN", "热度事件不属于当前域")
            try:
                occurred = datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00"))
            except (KeyError, TypeError, ValueError):
                raise KCEError("UNAVAILABLE", "热度事件时间无效") from None
            if occurred.tzinfo is None:
                raise KCEError("UNAVAILABLE", "热度事件时间无效")
            occurred = occurred.astimezone(timezone.utc)
            if occurred > as_of:
                raise KCEError("INVALID_ARGUMENT", "热度快照包含未来事件")
            asset_id, revision = row.get("asset_id"), row.get("revision")
            if not asset_id or not revision:
                continue
            key = (row.get("request_id"), asset_id, revision)
            group = groups.setdefault(key, {"score": 0.0, "useful_score": 0.0, "known": False,
                                            "useful": False, "negative": False})
            event_type, evidence, result = row.get("event_type"), row.get("evidence_kind"), row.get("result_code")
            weight = 0.0
            if event_type == "knowledge.feedback" and evidence == "explicit_eval":
                if result == "useful":
                    group["useful"] = True
                    group["known"] = True
                    age_days = (as_of - occurred).total_seconds() / 86400
                    group["useful_score"] = max(group["useful_score"], 3.0 * (2 ** (-age_days / HALF_LIFE_DAYS)))
                elif result in {"not_useful", "incorrect"}:
                    group["negative"] = True
                    group["known"] = True
            elif event_type == "knowledge.applied" and evidence in {"observed", "self_report"} and result == "ok":
                weight = 2.0 if evidence == "observed" else 1.0
                group["known"] = True
            elif event_type == "knowledge.read" and evidence == "observed" and result == "ok":
                weight = 0.5
                group["known"] = True
            if weight:
                age_days = (as_of - occurred).total_seconds() / 86400
                group["score"] = max(group["score"], weight * (2 ** (-age_days / HALF_LIFE_DAYS)))

        assets = {}
        for (_, asset_id, revision), group in groups.items():
            key = (asset_id, revision)
            current = assets.setdefault(key, {"usage": 0.0, "known": False})
            current["known"] |= group["known"]
            if group["negative"]:
                continue
            score = max(group["score"], group["useful_score"])
            current["usage"] += min(MAX_CONTRIBUTION, score)

        return {key: HeatValue(value["known"], value["usage"],
                               min(1.0, max(0.0, math.log1p(value["usage"]) / NORMALIZER)))
                for key, value in assets.items()}

    def lookup(self, asset_id: str, revision: str, as_of: datetime) -> HeatValue:
        return self.snapshot(as_of).get((asset_id, revision), HeatValue(False, 0.0, 0.0))
