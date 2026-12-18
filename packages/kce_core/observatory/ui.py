"""KCE-019：Observatory 只读本地静态 UI 视图与最小中心同步载荷；与 CLI 严格复用 build_report 同源指标。"""
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path

from .._job_utils import checked_dir, checked_subpath, write_temp_file
from ..errors import KCEError
from .report import build_report
from .store import EventStore


def build_ui_model(store: EventStore, domain_id: str, *, period: str = "day", day: str | None = None) -> dict:
    """复用 build_report 计算与 CLI 完全一致的 UI 指标模型；拒绝跨域。"""
    if getattr(store, "domain_id", None) != domain_id:
        raise KCEError("FORBIDDEN", "观测事件库不属于当前域")
    metrics = build_report(store, period=period, day=day)
    return dict(
        status="ok",
        domain_id=domain_id,
        source="build_report",
        period=metrics["period"],
        utc_start=metrics["utc_start"],
        utc_end_exclusive=metrics["utc_end_exclusive"],
        metrics=metrics,
        center_sync_enabled=False,
        warnings=[],
    )


def build_ui_model_safe(runtime_root: Path, domain_id: str, *, period: str = "day", day: str | None = None) -> dict:
    """安全加载单域观测库生成 UI 模型：错域一律 FORBIDDEN，缺失或损坏则显式降级且不伪造 0 值。"""
    r_root = checked_dir(runtime_root, "运行")
    obs_path = checked_subpath(r_root, "observatory.sqlite3", "观测库路径不允许链接")
    if not obs_path.exists():
        return dict(
            status="degraded",
            domain_id=domain_id,
            source="build_report",
            period=period,
            utc_start=None,
            utc_end_exclusive=None,
            metrics=None,
            center_sync_enabled=False,
            warnings=["observatory_db_missing"],
        )
    try:
        store = EventStore(r_root, domain_id, create=False)
        return build_ui_model(store, domain_id, period=period, day=day)
    except KCEError as error:
        if error.code == "FORBIDDEN":
            raise
        return dict(
            status="degraded",
            domain_id=domain_id,
            source="build_report",
            period=period,
            utc_start=None,
            utc_end_exclusive=None,
            metrics=None,
            center_sync_enabled=False,
            warnings=[f"observatory_unavailable:{error.code}"],
        )


def _fmt_metric(value) -> str:
    if value is None:
        return "Unknown (null)"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def render_observatory_html(ui_model: dict) -> str:
    """渲染零外链、离线自包含、HTML 转义的 Observatory 只读仪表盘。"""
    safe_domain = html.escape(str(ui_model.get("domain_id", "")))
    safe_status = html.escape(str(ui_model.get("status", "degraded")))
    safe_period = html.escape(str(ui_model.get("period", "")))
    safe_start = html.escape(str(ui_model.get("utc_start") or "Unknown (null)"))
    safe_end = html.escape(str(ui_model.get("utc_end_exclusive") or "Unknown (null)"))
    metrics = ui_model.get("metrics")

    embedded_json = (
        json.dumps(ui_model, ensure_ascii=True, sort_keys=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )

    if metrics is None:
        warnings = ", ".join(html.escape(str(w)) for w in ui_model.get("warnings", []))
        body_html = (
            f"<section class='card degraded'><h2>Observatory Degraded</h2>"
            f"<p>No metrics fabricated. Reason: <code>{warnings or 'unavailable'}</code></p></section>"
        )
    else:
        rows = [
            ("Total Events", _fmt_metric(metrics["total_events"])),
            ("Distinct Requests", _fmt_metric(metrics["distinct_requests"])),
            ("Search Requests", _fmt_metric(metrics["search_requests"])),
            ("Retrieved (Attempt)", _fmt_metric(metrics["retrieved_events"])),
            ("Applied (Total)", _fmt_metric(metrics["applied_events"])),
            ("Applied (Self-Report)", _fmt_metric(metrics["applied_self_report_events"])),
            ("Feedback Requests (Explicit)", _fmt_metric(metrics["feedback_requests"])),
            ("Conflicting Feedback Requests", _fmt_metric(metrics["conflicting_feedback_requests"])),
            ("Feedback Coverage", _fmt_metric(metrics["feedback_coverage"])),
            ("Effective Hit Rate", _fmt_metric(metrics["effective_hit_rate"])),
            ("Evaluated Requests", _fmt_metric(metrics["evaluated_requests"])),
            ("Task Success Rate", _fmt_metric(metrics["task_success_rate"])),
            ("Event Latency p95 (ms)", _fmt_metric(metrics["event_latency_p95_ms"])),
            ("Tokens In (Known Sum)", _fmt_metric(metrics["tokens_in"])),
            ("Tokens Out (Known Sum)", _fmt_metric(metrics["tokens_out"])),
        ]
        tr_html = "\n".join(
            f"<tr><th>{html.escape(label)}</th><td><code>{html.escape(val)}</code></td></tr>"
            for label, val in rows
        )
        body_html = f"<section class='card'><h2>Metrics (Single-Source with CLI)</h2><table>{tr_html}</table></section>"

    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>KCE Observatory - {safe_domain} ({safe_period})</title>\n"
        "<style>"
        "body{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#111;background:#fafafa}"
        ".meta{color:#444;font-size:.9rem}.card{background:#fff;border:1px solid #ddd;border-radius:8px;padding:1rem;margin-top:1rem}"
        ".degraded{border-color:#b45309;background:#fffbeb}"
        "table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.4rem .5rem;border-bottom:1px solid #eee}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>KCE Observatory ({safe_domain})</h1>\n"
        f"<p class=\"meta\">Status: <code>{safe_status}</code> | Period: <code>{safe_period}</code> | "
        f"UTC: <code>{safe_start}</code> .. <code>{safe_end}</code> (exclusive) | Center Sync: <code>disabled</code></p>\n"
        f"{body_html}\n"
        "<p class=\"meta\">Read-only redacted view. Missing values are shown as Unknown (null), never coerced to 0. "
        "Retrieved attempts are strictly separated from applied usage.</p>\n"
        f"<script type=\"application/json\" id=\"kce-observatory-data\">{embedded_json}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def export_observatory_ui(runtime_root: Path, domain_id: str, *, period: str = "day", day: str | None = None) -> dict:
    """将离线自包含 Observatory HTML 导出至 runtime_root/reports/observatory/<period>-<day>.html。"""
    r_root = checked_dir(runtime_root, "运行")
    ui_model = build_ui_model_safe(r_root, domain_id, period=period, day=day)
    label_day = day or datetime.now(timezone.utc).date().isoformat()
    rel_path = f"reports/observatory/{period}-{label_day}.html"
    target = checked_subpath(r_root, rel_path, "Observatory UI 输出路径不允许链接")
    html_bytes = render_observatory_html(ui_model).encode("utf-8")
    temp = write_temp_file(target, html_bytes)
    temp.replace(target)
    return dict(
        domain_id=domain_id,
        status=ui_model["status"],
        html_path=rel_path,
        sha256=hashlib.sha256(html_bytes).hexdigest(),
        ui_model=ui_model,
    )


def prepare_center_sync_payload(
    store: EventStore,
    domain_id: str,
    *,
    authorized: bool = False,
    period: str = "week",
    day: str | None = None,
) -> dict:
    """可选中心聚合同步载荷：默认关闭（未显式授权拒绝），仅含最小域内聚合计数，绝不含明细/原文/ID。"""
    if not authorized:
        raise KCEError("FORBIDDEN", "中心聚合同步默认关闭，需要显式域授权")
    if getattr(store, "domain_id", None) != domain_id:
        raise KCEError("FORBIDDEN", "观测事件库不属于当前域")
    metrics = build_report(store, period=period, day=day)
    return dict(
        domain_id=domain_id,
        sync_mode="explicit_authorized_minimal_aggregate",
        period=metrics["period"],
        utc_start=metrics["utc_start"],
        utc_end_exclusive=metrics["utc_end_exclusive"],
        aggregates=dict(
            total_events=metrics["total_events"],
            distinct_requests=metrics["distinct_requests"],
            search_requests=metrics["search_requests"],
            retrieved_events=metrics["retrieved_events"],
            applied_events=metrics["applied_events"],
            applied_self_report_events=metrics["applied_self_report_events"],
            feedback_coverage=metrics["feedback_coverage"],
            effective_hit_rate=metrics["effective_hit_rate"],
            task_success_rate=metrics["task_success_rate"],
            event_latency_p95_ms=metrics["event_latency_p95_ms"],
        ),
    )
