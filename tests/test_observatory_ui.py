"""KCE-019：Observatory UI 与 CLI 同源指标一致、未知值与覆盖率、跨域拒绝、故障降级与中心同步门禁测试。"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

from kce_core.errors import KCEError
from kce_core.observatory.report import build_report
from kce_core.observatory.store import EventStore

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def _event(
    event_id: str,
    request_id: str,
    event_type: str,
    *,
    domain: str = "demo",
    evidence_kind: str = "observed",
    result_code: str = "ok",
    asset_kind: str = "knowledge",
    asset_id: str | None = "KB-1",
    revision: str | None = "1",
    latency_ms: int | None = 42,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
) -> dict:
    return dict(
        event_id=event_id,
        request_id=request_id,
        domain=domain,
        harness="codex",
        event_type=event_type,
        asset_kind=asset_kind,
        asset_id=asset_id,
        revision=revision,
        occurred_at="2026-12-18T10:00:00Z",
        evidence_kind=evidence_kind,
        result_code=result_code,
        latency_ms=latency_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
    )


class ObservatoryUITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.runtime_root = self.base / "runtime"
        self.runtime_root.mkdir()
        (self.base / "knowledge").mkdir()
        (self.base / "capabilities").mkdir()

    def test_ui_and_cli_single_source_parity_null_unknowns_and_retrieved_vs_applied(self):
        from kce_core.observatory.ui import build_ui_model, export_observatory_ui, render_observatory_html

        store = EventStore(self.runtime_root, "demo", create=True, clock=lambda: NOW)
        # 2 searches, 2 retrieved, 1 self-report applied, 1 explicit useful feedback (coverage = 0.5), no tokens recorded (None!)
        store.append(_event("ev-1", "req-1", "knowledge.searched", asset_kind="knowledge", asset_id=None, revision=None))
        store.append(_event("ev-2", "req-1", "knowledge.retrieved", result_code="unknown"))
        store.append(_event("ev-3", "req-1", "knowledge.applied", evidence_kind="self_report", result_code="ok"))
        store.append(_event("ev-4", "req-1", "knowledge.feedback", evidence_kind="explicit_eval", result_code="useful"))
        store.append(_event("ev-5", "req-2", "knowledge.searched", asset_kind="knowledge", asset_id=None, revision=None))
        store.append(_event("ev-6", "req-2", "knowledge.retrieved", result_code="unknown"))

        for period in ("day", "week"):
            cli_metrics = build_report(store, period=period, day="2026-12-18")
            ui_model = build_ui_model(store, "demo", period=period, day="2026-12-18")
            self.assertEqual(ui_model["status"], "ok")
            self.assertEqual(ui_model["domain_id"], "demo")
            # Exact single-source parity with build_report
            self.assertEqual(ui_model["metrics"], cli_metrics)
            # Retrieved vs applied strictly separated
            self.assertEqual(ui_model["metrics"]["retrieved_events"], 2)
            self.assertEqual(ui_model["metrics"]["applied_events"], 1)
            self.assertEqual(ui_model["metrics"]["applied_self_report_events"], 1)
            # Coverage explicit, missing tokens remain None (never 0)
            self.assertEqual(ui_model["metrics"]["feedback_coverage"], 0.5)
            self.assertIsNone(ui_model["metrics"]["tokens_in"])
            self.assertIsNone(ui_model["metrics"]["task_success_rate"])

            html_text = render_observatory_html(ui_model)
            self.assertIn("Unknown (null)", html_text)
            self.assertIn("Retrieved (Attempt)", html_text)
            self.assertIn("Applied (Total)", html_text)
            self.assertNotIn("http://", html_text)
            self.assertNotIn("https://", html_text)

            match = re.search(
                r'<script type="application/json" id="kce-observatory-data">(.*?)</script>',
                html_text,
                re.DOTALL,
            )
            self.assertIsNotNone(match)
            embedded = json.loads(match.group(1))
            self.assertEqual(embedded["metrics"], cli_metrics)

        exported = export_observatory_ui(self.runtime_root, "demo", period="week", day="2026-12-18")
        self.assertTrue((self.runtime_root / exported["html_path"]).is_file())

    def test_cross_domain_denied_corrupt_db_degrades_and_center_sync_disabled_by_default(self):
        from kce_core.observatory.ui import build_ui_model, build_ui_model_safe, prepare_center_sync_payload

        store = EventStore(self.runtime_root, "demo", create=True, clock=lambda: NOW)
        store.append(_event("ev-1", "req-1", "knowledge.searched", asset_kind="knowledge", asset_id=None, revision=None))

        # Cross-domain refused even in safe mode
        with self.assertRaises(KCEError) as e_cross:
            build_ui_model(store, "other-domain", period="day", day="2026-12-18")
        self.assertEqual(e_cross.exception.code, "FORBIDDEN")
        with self.assertRaises(KCEError) as e_cross_safe:
            build_ui_model_safe(self.runtime_root, "other-domain", period="day", day="2026-12-18")
        self.assertEqual(e_cross_safe.exception.code, "FORBIDDEN")

        # Center sync disabled by default -> FORBIDDEN
        with self.assertRaises(KCEError) as e_sync:
            prepare_center_sync_payload(store, "demo", period="week", day="2026-12-18")
        self.assertEqual(e_sync.exception.code, "FORBIDDEN")

        # Explicitly authorized center sync exports minimal aggregated fields only
        payload = prepare_center_sync_payload(store, "demo", authorized=True, period="week", day="2026-12-18")
        self.assertEqual(payload["domain_id"], "demo")
        self.assertEqual(payload["sync_mode"], "explicit_authorized_minimal_aggregate")
        self.assertNotIn("events", payload)
        self.assertNotIn("request_id", json.dumps(payload))
        self.assertNotIn("ev-1", json.dumps(payload))

        # Corrupt observatory.sqlite3 degrades cleanly without fabricating 0s
        (self.runtime_root / "observatory.sqlite3").write_bytes(b"CORRUPT_DB")
        degraded = build_ui_model_safe(self.runtime_root, "demo", period="day", day="2026-12-18")
        self.assertEqual(degraded["status"], "degraded")
        self.assertIsNone(degraded["metrics"])

        # Missing observatory.sqlite3 degrades cleanly
        (self.runtime_root / "observatory.sqlite3").unlink()
        missing = build_ui_model_safe(self.runtime_root, "demo", period="day", day="2026-12-18")
        self.assertEqual(missing["status"], "degraded")
        self.assertIsNone(missing["metrics"])

    def test_cli_report_html_matches_json(self):
        store = EventStore(self.runtime_root, "demo", create=True, clock=lambda: NOW)
        store.append(_event("ev-1", "req-1", "knowledge.searched", asset_kind="knowledge", asset_id=None, revision=None))
        store.append(_event("ev-2", "req-1", "knowledge.retrieved", result_code="unknown"))

        config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        config.update(domain_id="demo", knowledge_root="knowledge", capability_root="capabilities", runtime_root="runtime")
        config_path = self.base / "deployment.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "packages")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        res_json = subprocess.run(
            [sys.executable, "-m", "kce_core", "report", "--config", str(config_path), "--period", "week", "--date", "2026-12-18", "--format", "json"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        json_data = json.loads(res_json.stdout)["data"]

        res_html = subprocess.run(
            [sys.executable, "-m", "kce_core", "report", "--config", str(config_path), "--period", "week", "--date", "2026-12-18", "--format", "html"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_html.returncode, 0, res_html.stderr)
        match = re.search(
            r'<script type="application/json" id="kce-observatory-data">(.*?)</script>',
            res_html.stdout,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        self.assertEqual(json.loads(match.group(1))["metrics"], json_data)


if __name__ == "__main__":
    unittest.main()
