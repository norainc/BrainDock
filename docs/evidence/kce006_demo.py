"""只在新建合成域执行真实 SQLite/CLI 验证；无网络、真实数据或 Git 写入。"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.errors import KCEError
from kce_core.observatory.store import EventStore

now = datetime.now(timezone.utc)
base = ROOT / "runtime/kce006" / now.strftime("demo-%Y%m%dT%H%M%S")
base.mkdir(parents=True)
checks = []


def check(name, passed):
    checks.append(dict(name=name, passed=bool(passed)))


def reject(name, code, function, *args):
    try:
        function(*args)
    except KCEError as error:
        check(name, error.code == code)
    else:
        check(name, False)


domains = []
for domain in ("demo-a", "demo-b"):
    directory = base / domain
    (directory / "runtime").mkdir(parents=True)
    config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
    config.update(domain_id=domain, runtime_root="runtime")
    config_path = directory / "deployment.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    domains.append((config_path, EventStore(directory / "runtime", domain, create=True, clock=lambda: now)))
config_path, store = domains[0]
event = dict(event_id="evt-demo-search", request_id="req-demo-001", domain="demo-a", harness="codex",
             event_type="knowledge.searched", asset_kind="knowledge", asset_id=None, revision=None,
             occurred_at=now.isoformat(), evidence_kind="observed", result_code="ok")
check("real-sqlite-append", store.append(event) == "recorded")
check("real-sqlite-idempotent-retry", store.append(event) == "duplicate")
reject("conflicting-retry-refused", "CONFLICT", store.append, event | {"result_code": "failed"})
reject("unknown-body-field-refused", "INVALID_ARGUMENT", store.append, event | {"query": "SYNTHETIC_NEVER_LOG_THIS"})
for identifier, kind, evidence, result in (("retrieved", "knowledge.retrieved", "observed", "ok"),
                                         ("feedback", "knowledge.feedback", "explicit_eval", "useful"),
                                         ("applied", "knowledge.applied", "self_report", "ok")):
    store.append(event | dict(event_id="evt-demo-" + identifier, event_type=kind,
                 asset_id="KB-SYNTHETIC-001", revision="1", evidence_kind=evidence, result_code=result))
reject("wrong-domain-database-refused", "FORBIDDEN", EventStore, domains[1][1].root, "demo-a")
check("second-domain-remains-empty", domains[1][1].read_events("2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z") == [])
environment = os.environ.copy()
environment.update(PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="0", PYTHONIOENCODING="ascii")
reports = {}
for format in ("json", "markdown"):
    command = [sys.executable, "-m", "kce_core", "report", "--config", str(config_path),
               "--period", "day", "--date", now.date().isoformat(), "--format", format]
    result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=20)
    reports[format] = dict(command=command, exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)
    check("cli-" + format + "-success", result.returncode == 0)
report = json.loads(reports["json"]["stdout"])["data"]
check("unknown-usage-not-zero", report["tokens_in"] is None and report["tokens_in_known_events"] == 0)
check("feedback-and-self-report-separated", report["effective_hit_rate"] == 1 and report["retrieved_events"] == 1 and report["applied_self_report_events"] == 1)
check("reports-have-no-asset-or-request-identifiers", all("KB-SYNTHETIC" not in item["stdout"] and "req-demo-001" not in item["stdout"] for item in reports.values()))
backup = store.backup("snapshot.sqlite3")
with closing(sqlite3.connect(backup)) as connection:
    check("backup-api-preserves-committed-events", connection.execute("SELECT count(*) FROM event_log").fetchone()[0] == 4)
reject("backup-never-overwrites", "CONFLICT", store.backup, "snapshot.sqlite3")
check("no-automatic-retention-delete", len(store.read_events("2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z")) == 4)
expired = EventStore(store.root, "demo-a", clock=lambda: now + timedelta(days=31))
check("explicit-retention-removes-only-expired-fixture-rows", expired.prune() == 4)
reject("expired-event-replay-refused", "INVALID_ARGUMENT", expired.append, event)
check("forbidden-body-absent-from-db-and-backup", all(b"SYNTHETIC_NEVER_LOG_THIS" not in path.read_bytes() for path in (store.path, backup)))
output = dict(verified_at=now.isoformat(), fixture=str(base), python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
              checks=checks, failed=sum(not item["passed"] for item in checks), reports=reports,
              scope="New synthetic domains, real SQLite WAL/backup and actual CLI; no OS isolation, encryption, model or production certification.")
(ROOT / "docs/evidence/KCE-006-demo.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
print(json.dumps(dict(checks=len(checks), failed=output["failed"], sqlite=sqlite3.sqlite_version)))
raise SystemExit(bool(output["failed"]))
