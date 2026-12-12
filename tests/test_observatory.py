"""真实临时 SQLite、明确反馈/null 语义及无正文持久化验证。"""
from datetime import datetime, timedelta, timezone
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import yaml

from kce_core.errors import KCEError
from kce_core.observatory.events import validate_event
from kce_core.observatory.store import EventStore, EventCollector
from kce_core.observatory.report import build_report, markdown_report

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def event(identifier="evt-001", **changes):
    return dict(event_id=identifier, request_id="req-001", domain="demo", harness="codex",
                event_type="knowledge.retrieved", asset_kind="knowledge", asset_id="KB-DEMO-001", revision="1",
                occurred_at="2026-11-30T11:00:00Z", evidence_kind="observed", result_code="ok",
                latency_ms=None, tokens_in=None, tokens_out=None, **changes)


def changed(identifier="evt-001", **changes):
    return event(identifier) | changes


class ObservatoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.clock = NOW
        self.store = EventStore(self.root, "demo", create=True, clock=lambda: self.clock)

    def reject(self, code, function, *args, **kwargs):
        with self.assertRaises(KCEError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def rows(self):
        return self.store.read_events("2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z")

    def test_forbidden_payload_and_unsafe_values_never_persist(self):
        for change in ({"query": "SYNTHETIC_SECRET_BODY"}, {"payload": {"token": "SYNTHETIC_SECRET_BODY"}},
                       {"result_code": "SYNTHETIC_SECRET_BODY"}, {"request_id": "full query words"},
                       {"work_ref": "my private task summary"}, {"latency_ms": True},
                       {"tokens_in": 1.0}, {"tokens_out": 2**64},
                       {"occurred_at": "invalid"}, {"asset_kind": "capability"}):
            with self.subTest(change=change):
                self.reject("INVALID_ARGUMENT", self.store.append, changed(**change))
        self.assertEqual(self.rows(), [])
        self.assertNotIn(b"SYNTHETIC_SECRET_BODY", self.store.path.read_bytes())

    def test_cross_domain_and_database_rebinding_refused(self):
        self.reject("FORBIDDEN", self.store.append, changed(domain="other"))
        self.reject("FORBIDDEN", EventStore, self.root, "other")
        second = self.root / "second"
        second.mkdir()
        separate = EventStore(second, "other", create=True, clock=lambda: NOW)
        separate.append(changed(domain="other"))
        self.assertEqual(len(separate.read_events("2026-11-30T00:00:00Z", "2026-12-01T00:00:00Z")), 1)
        self.assertEqual(self.rows(), [])

    def test_idempotency_conflict_and_utc_canonicalization(self):
        original = event()
        self.assertEqual(self.store.append(original), "recorded")
        self.assertEqual(self.store.append(changed(occurred_at="2026-11-30T19:00:00+08:00")), "duplicate")
        self.reject("CONFLICT", self.store.append, changed(result_code="failed"))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(original["occurred_at"], "2026-11-30T11:00:00Z")

    def test_wal_schema_and_unknown_version_rejected(self):
        with closing(sqlite3.connect(self.store.path)) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            connection.execute("PRAGMA user_version=999")
        self.reject("UNSUPPORTED", self.store.append, event())
        self.reject("UNSUPPORTED", EventStore, self.root, "demo")

    def test_missing_corrupt_or_foreign_database_not_overwritten(self):
        empty = self.root / "missing"
        empty.mkdir()
        self.reject("UNAVAILABLE", EventStore, empty, "demo")
        self.assertEqual(list(empty.iterdir()), [])
        corrupt = empty / "observatory.sqlite3"
        corrupt.write_bytes(b"SYNTHETIC_NOT_SQLITE")
        self.reject("UNAVAILABLE", EventStore, empty, "demo", create=True)
        self.assertEqual(corrupt.read_bytes(), b"SYNTHETIC_NOT_SQLITE")

    def test_locked_database_fails_without_raw_error_and_collector_counts_loss(self):
        connection = sqlite3.connect(self.store.path)
        self.addCleanup(connection.close)
        connection.execute("BEGIN IMMEDIATE")
        collector = EventCollector(self.store)
        self.assertFalse(collector.try_record(event()))
        self.assertEqual(collector.dropped_count, 1)
        connection.rollback()
        self.assertTrue(collector.try_record(event()))
        self.assertEqual(collector.recorded_count, 1)

    def test_explicit_retention_and_old_replay_denied(self):
        self.store.append(event())
        self.clock += timedelta(days=31)
        self.assertEqual(len(self.rows()), 1)  # 没有后台删除。
        self.assertEqual(self.store.prune(), 1)
        self.reject("INVALID_ARGUMENT", self.store.append, event())
        self.assertEqual(self.rows(), [])

    def test_future_timestamp_refused(self):
        self.reject("INVALID_ARGUMENT", self.store.append, changed(occurred_at="2027-01-01T00:00:00Z"))

    def test_existing_non_wal_mode_not_silently_accepted(self):
        with closing(sqlite3.connect(self.store.path)) as connection:
            connection.execute("PRAGMA journal_mode=DELETE")
        self.reject("UNSUPPORTED", EventStore, self.root, "demo")

    def test_report_rejects_tampered_rows_without_leaking_text(self):
        self.store.append(event())
        with closing(sqlite3.connect(self.store.path)) as connection:
            connection.execute("UPDATE event_log SET event_type='SYNTHETIC_PRIVATE_TEXT'")
            connection.commit()
        self.reject("UNAVAILABLE", build_report, self.store, day="2026-11-30")

    def test_database_and_backup_sidecar_links_refused(self):
        target = self.root / "sentinel"
        target.mkdir()
        marker = target / "marker"
        marker.write_bytes(b"SYNTHETIC_SENTINEL")
        for name in ("observatory.sqlite3-wal", "backup.sqlite3-journal"):
            link = self.root / name
            if link.exists():
                self.assertEqual(link.stat().st_size, 0)
                link.unlink()  # 仅本测试已关闭连接产生的空 sidecar。
            try:
                link.symlink_to(target, target_is_directory=True)
            except OSError:
                result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            try:
                if name.startswith("observatory"):
                    self.reject("FORBIDDEN", self.store.append, event())
                else:
                    self.reject("FORBIDDEN", self.store.backup, "backup.sqlite3")
            finally:
                link.rmdir() if os.name == "nt" else link.unlink()
        self.assertEqual(marker.read_bytes(), b"SYNTHETIC_SENTINEL")

    def test_sqlite_backup_is_consistent_and_never_overwrites(self):
        self.store.append(event())
        target = self.store.backup("backup.sqlite3")
        with closing(sqlite3.connect(target)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM event_log").fetchone()[0], 1)
        self.reject("CONFLICT", self.store.backup, "backup.sqlite3")
        self.reject("FORBIDDEN", self.store.backup, "../escape.sqlite3")

    def test_report_unknown_tokens_feedback_and_retrieved_not_applied(self):
        self.store.append(event())
        report = build_report(self.store, period="day", day="2026-11-30")
        self.assertEqual(report["retrieved_events"], 1)
        self.assertEqual(report["applied_events"], 0)
        self.assertIsNone(report["effective_hit_rate"])
        self.assertIsNone(report["tokens_in"])
        self.assertEqual(report["tokens_in_known_events"], 0)
        self.assertNotIn("req-001", json.dumps(report))
        self.assertNotIn("KB-DEMO", markdown_report(report))

    def test_report_deduplicates_feedback_and_keeps_self_report_separate(self):
        self.store.append(changed("evt-search", event_type="knowledge.searched", asset_id=None, revision=None))
        self.store.append(changed("evt-feedback", event_type="knowledge.feedback", result_code="useful", evidence_kind="explicit_eval"))
        self.store.append(changed("evt-feedback-2", event_type="knowledge.feedback", result_code="useful", evidence_kind="explicit_eval"))
        self.store.append(changed("evt-self", event_type="knowledge.applied", evidence_kind="self_report"))
        report = build_report(self.store, period="week", day="2026-11-30")
        self.assertEqual(report["search_requests"], 1)
        self.assertEqual(report["feedback_requests"], 1)
        self.assertEqual(report["effective_hit_rate"], 1.0)
        self.assertEqual(report["applied_self_report_events"], 1)
        self.store.append(changed("evt-negative", event_type="knowledge.feedback", result_code="incorrect", evidence_kind="explicit_eval"))
        report = build_report(self.store, period="week", day="2026-11-30")
        self.assertEqual(report["conflicting_feedback_requests"], 1)
        self.assertIsNone(report["effective_hit_rate"])

    def test_utc_date_boundary_and_known_zero_usage(self):
        self.store.append(changed(occurred_at="2026-11-30T00:30:00+08:00", tokens_in=0, latency_ms=12))
        today = build_report(self.store, period="day", day="2026-11-30")
        yesterday = build_report(self.store, period="day", day="2026-11-29")
        self.assertEqual(today["total_events"], 0)
        self.assertEqual(yesterday["total_events"], 1)
        self.assertEqual(yesterday["tokens_in"], 0)
        self.assertEqual(yesterday["tokens_in_known_events"], 1)
        self.assertEqual(yesterday["event_latency_p95_ms"], 12)

    def test_cli_report_json_markdown_and_missing_no_creation(self):
        self.store.append(event())
        config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        config.update(domain_id="demo", runtime_root="runtime")
        runtime = self.root / "runtime"
        runtime.mkdir()
        # CLI 使用配置的独立 runtime，不能从任意 DB 路径切域。
        cli_store = EventStore(runtime, "demo", create=True, clock=lambda: NOW)
        cli_store.append(event())
        config_path = self.root / "deployment.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        environment = os.environ.copy()
        environment.update(PYTHONUTF8="0", PYTHONIOENCODING="ascii")
        for format in ("json", "markdown"):
            result = subprocess.run([sys.executable, "-m", "kce_core", "report", "--config", str(config_path),
                "--period", "day", "--date", "2026-11-30", "--format", format], env=environment, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("KB-DEMO", result.stdout)
            if format == "json":
                self.assertEqual(json.loads(result.stdout)["data"]["total_events"], 1)
        config["runtime_root"] = "not-created"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "kce_core", "report", "--config", str(config_path)], capture_output=True)
        self.assertEqual(result.returncode, 5)
        self.assertFalse((self.root / "not-created").exists())


class ReadEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_domain_collector_drops_event_without_blocking_authorized_read(self):
        from test_basic_memory import FileBackend, document
        from test_foundation import note
        from kce_core.knowledge import KnowledgeAdapter, ReadGrant
        import hashlib
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            (root / "wiki").mkdir()
            raw = document(note() | {"status": "verified"}).encode("utf-8")
            (root / "wiki/a.md").write_bytes(raw)
            other = root / "other-runtime"
            other.mkdir()
            store = EventStore(other, "other", create=True)
            collector = EventCollector(store)
            grant = ReadGrant("demo", "KB-TEST-001", "wiki/a.md", 1, hashlib.sha256(raw).hexdigest(), 1, "reviewer")
            adapter = KnowledgeAdapter(root, "demo", FileBackend(root), lambda identifier: grant, event_collector=collector)
            self.assertEqual((await adapter.read(grant.id))["id"], grant.id)
            self.assertEqual(collector.dropped_count, 1)
            self.assertEqual(store.read_events("2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z"), [])

    async def test_storage_failure_does_not_weaken_read_authorization(self):
        from test_basic_memory import FileBackend, document
        from test_foundation import note
        from kce_core.knowledge import KnowledgeAdapter, ReadGrant
        import hashlib
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            (root / "wiki").mkdir()
            path = root / "wiki/a.md"
            raw = document(note() | {"status": "verified"}).encode("utf-8")
            path.write_bytes(raw)
            store = EventStore(root, "demo", create=True)
            collector = EventCollector(store)
            grant = ReadGrant("demo", "KB-TEST-001", "wiki/a.md", 1, hashlib.sha256(raw).hexdigest(), 1, "reviewer")
            adapter = KnowledgeAdapter(root, "demo", FileBackend(root), lambda identifier: grant if identifier == grant.id else None,
                                       event_collector=collector)
            await adapter.read(grant.id)
            self.assertEqual(collector.recorded_count, 1)
            store.path.write_bytes(b"SYNTHETIC_CORRUPT_DB")
            result = await adapter.read(grant.id)
            self.assertEqual(result["id"], grant.id)
            self.assertEqual(collector.dropped_count, 1)
            with self.assertRaises(KCEError) as error:
                await adapter.read("not-approved")
            self.assertEqual(error.exception.code, "FORBIDDEN")
