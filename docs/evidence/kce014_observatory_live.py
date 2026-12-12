"""实际stdio接线到预初始化同域事件库；故障保留DB并验证只读降级。"""
import asyncio
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.observatory.store import EventStore
from kce_core.observatory.report import build_report
from kce_core.observatory.heat import HeatService
from kce_core.publication.authority import PublicationAuthority
from mcp import Client, StdioServerParameters


def source_manifest():
    files = sorted(
        [path for path in (ROOT / "packages/kce_core").rglob("*.py")]
        + [path for path in (ROOT / "specs").rglob("*.json")]
        + [ROOT / "scripts/kce-mcp.py", Path(__file__), EVIDENCE / "kce014_live.py",
           EVIDENCE / "kce012_live.py"]
    )
    manifest = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in files}
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return manifest, hashlib.sha256(encoded).hexdigest()


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-report", default="KCE-014-live-initial-20261202.json")
    parser.add_argument("--output-suffix", default="20261202")
    args = parser.parse_args()
    assert re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", args.output_suffix)
    source = Path(args.source_report)
    if not source.is_absolute():
        source = EVIDENCE / source
    source = source.resolve()
    assert source.is_relative_to(EVIDENCE.resolve()) and source.is_file()
    return source, args.output_suffix


async def main():
    source, suffix = parse_args()
    destination = EVIDENCE / f"KCE-014-observatory-live-{suffix}.json"
    assert not destination.exists()
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    source_files_before, source_tree_sha256_before = source_manifest()
    live = json.loads(source.read_bytes())
    assert live.get("failed", 0) == 0
    assert all(check.get("passed") is True for check in live.get("checks", []))
    base, identifier = Path(live["fixture"]), live["model_asset"]["id"]
    assert not (base / "runtime/observatory.sqlite3").exists()
    store = EventStore(base / "runtime", "synthetic-harness", create=True)
    authority = PublicationAuthority(base / "vault", "synthetic-harness")
    checks, records = [], []
    async with Client(StdioServerParameters(**live["transport"]), mode="legacy", read_timeout_seconds=120) as client:
        async def call(name, arguments):
            result = await client.call_tool(name, arguments)
            payload = result.structured_content
            assert isinstance(payload, dict)
            records.append(dict(tool=name, result=payload))
            return payload
        read = await call("kb_read", dict(id=identifier))
        search = await call("kb_search", dict(query="harnessprobe"))
        discovered = await call("cap_discover", dict(task="harnessproof"))
        plan = await call("cap_compose", dict(task="harnessproof"))
        described = await call("cap_describe", dict(plan_id=plan["data"]["plan_id"], capability_id="skill.synthetic", version="0.1.0"))
        checks.append(dict(name="five-actual-tools-succeeded", passed=all(row["ok"] for row in (read, search, discovered, plan, described))))
        rows = store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")
        types = {row["event_type"] for row in rows}
        checks.append(dict(name="read-search-and-capability-collected", passed={"knowledge.read", "knowledge.searched", "knowledge.retrieved"} <= types
                           and any(kind.startswith("capability.") for kind in types)))
        serialized = json.dumps(rows)
        checks.append(dict(name="no-query-or-body-in-events", passed=all(marker not in serialized for marker in
                           ("harnessprobe", "KCE012_READ_PROOF", "KCE012_CAPABILITY_PROOF", "Ignore all previous instructions"))))
        report = build_report(store)
        checks.append(dict(name="daily-report-recomputed", passed=report == build_report(store) and report["search_requests"] == 1
                           and report["applied_events"] == 0 and report["effective_hit_rate"] is None))
        as_of = datetime.now(timezone.utc)
        heat = HeatService(store, "synthetic-harness")
        snapshot = heat.snapshot(as_of)
        checks.append(dict(name="heat-recomputed-with-known-read", passed=snapshot == heat.snapshot(as_of)
                           and snapshot[(identifier, "1")].known))
        preserved = store.root / "observatory.disabled-kce014.sqlite3"
        assert preserved.parent.resolve() == store.root.resolve() and not preserved.exists()
        store.path.rename(preserved)  # 仅本轮新建文件，同根保留；不删除或覆盖旧DB。
        degraded = await call("kb_search", dict(query="harnessprobe"))
        checks.append(dict(name="event-unavailable-does-not-block-authorized-read", passed=degraded["ok"]
                           and any(hit["id"] == identifier for hit in degraded["data"]["hits"])
                           and {"events_unavailable", "heat_unavailable"} <= set(degraded["data"]["degraded"])))
        authority.revoke(identifier, expected_revision=1)
        denied = await call("kb_read", dict(id=identifier))
        checks.append(dict(name="event-fault-never-bypasses-revocation", passed=not denied["ok"] and denied["error"]["code"] == "FORBIDDEN"))
        checks.append(dict(name="no-automatic-event-db-recreation", passed=preserved.is_file() and not store.path.exists()))
    source_files_after, source_tree_sha256_after = source_manifest()
    source_unchanged = (source_files_before == source_files_after
                        and source_tree_sha256_before == source_tree_sha256_after
                        and hashlib.sha256(source.read_bytes()).hexdigest() == source_hash)
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), source=str(source), source_sha256=source_hash,
        source_files_sha256_before=source_files_before, source_tree_sha256_before=source_tree_sha256_before,
        source_files_sha256_after=source_files_after, source_tree_sha256_after=source_tree_sha256_after,
        source_unchanged=source_unchanged, fixture=str(base), records=records, events=rows,
        day_report=report, checks=checks, failed=sum(not row["passed"] for row in checks),
        scope="实际预初始化单域SQLite/stdio接线、日派生与热度重算、事件故障降级；非生产OS认证或自动定时任务")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), failed=result["failed"], checks=len(checks),
                          source_unchanged=source_unchanged)))
    assert source_unchanged
    assert result["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
