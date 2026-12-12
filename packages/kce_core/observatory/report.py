"""只读计算 UTC 窗口的基础指标；不推断应用、成功或 Token 节省。"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import math

from ..errors import KCEError


def build_report(store, *, period="day", day=None) -> dict:
    try:
        selected = date.fromisoformat(day) if day is not None else datetime.now(timezone.utc).date()
        if period not in {"day", "week"}:
            raise ValueError()
        start = selected - timedelta(days=6 if period == "week" else 0)
        end = selected + timedelta(days=1)
    except (TypeError, ValueError, OverflowError):
        raise KCEError("INVALID_ARGUMENT", "报告日期或周期无效") from None
    events = store.read_events(start.isoformat() + "T00:00:00Z", end.isoformat() + "T00:00:00Z")
    counts = Counter(event["event_type"] for event in events)
    searches = {event["request_id"] for event in events if event["event_type"] == "knowledge.searched"}
    feedback = defaultdict(set)
    evaluations = defaultdict(set)
    for event in events:
        if event["evidence_kind"] == "explicit_eval":
            if event["event_type"] == "knowledge.feedback" and event["request_id"] in searches and event["result_code"] in {"useful", "not_useful", "incorrect"}:
                feedback[event["request_id"]].add(event["result_code"] == "useful")
            if event["event_type"] == "task.evaluated" and event["result_code"] in {"ok", "failed"}:
                evaluations[event["request_id"]].add(event["result_code"] == "ok")
    known = [values for values in feedback.values() if len(values) == 1]
    known_tasks = [values for values in evaluations.values() if len(values) == 1]
    latency = sorted(event["latency_ms"] for event in events if event["latency_ms"] is not None)
    result = dict(period=period, utc_start=start.isoformat(), utc_end_exclusive=end.isoformat(), total_events=len(events),
        distinct_requests=len({event["request_id"] for event in events}), event_counts=dict(sorted(counts.items())),
        retrieved_events=counts["knowledge.retrieved"], applied_events=counts["knowledge.applied"],
        applied_self_report_events=sum(event["event_type"] == "knowledge.applied" and event["evidence_kind"] == "self_report" for event in events),
        search_requests=len(searches), feedback_requests=len(known), conflicting_feedback_requests=sum(len(values) > 1 for values in feedback.values()),
        feedback_coverage=len(known) / len(searches) if searches else None,
        effective_hit_rate=sum(True in values for values in known) / len(known) if known else None,
        task_success_rate=sum(True in values for values in known_tasks) / len(known_tasks) if known_tasks else None,
        evaluated_requests=len(known_tasks), event_latency_samples=len(latency),
        event_latency_p95_ms=latency[math.ceil(len(latency) * .95) - 1] if latency else None)
    for field in ("tokens_in", "tokens_out"):
        values = [event[field] for event in events if event[field] is not None]
        result[field] = sum(values) if values else None
        result[field + "_known_events"] = len(values)
    return result


def markdown_report(report: dict) -> str:
    def display(value):
        return "未知" if value is None else str(value)
    return (f"# KCE 事件基础报告\n\nUTC：{report['utc_start']} 至 {report['utc_end_exclusive']}（不含）\n\n"
            f"- 事件数：{report['total_events']}\n- 检索返回：{report['retrieved_events']}\n"
            f"- 应用事件：{report['applied_events']}（含自报 {report['applied_self_report_events']}）\n"
            f"- 明确反馈覆盖：{display(report['feedback_coverage'])}\n"
            f"- 有效命中率：{display(report['effective_hit_rate'])}\n"
            f"- 输入 Token 合计：{display(report['tokens_in'])}\n\n"
            "仅选定窗口的脱敏事件；缺失及冲突反馈不计成功，检索返回不等于应用。\n")
