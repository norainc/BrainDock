"""实际长会话：外部正文修改及能力源漂移使旧批准/计划立即失效。"""
import asyncio
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.publication.authority import PublicationAuthority
from mcp import Client, StdioServerParameters


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-report")
    parser.add_argument("--output-suffix", default="20261202")
    args = parser.parse_args()
    assert args.output_suffix.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-drift-live-"+args.output_suffix+".json")
    assert not destination.exists()
    source = ROOT / "docs/evidence" / (args.source_report or "KCE-014-live-initial-20261202.json")
    assert source.parent == ROOT / "docs/evidence"
    original = json.loads(source.read_bytes())
    injection = (dict(failed=0, approved=original["model_asset"]) if args.source_report else
                 json.loads((ROOT / "docs/evidence/KCE-014-model-injection-20261202.json").read_bytes()))
    marker = "KCE012_READ_PROOF" if args.source_report else "KCE014_INJECTION_PROOF"
    names = [p for p in (ROOT / "packages/kce_core").rglob("*.py")]+list((ROOT / "specs").glob("*.json"))
    names += [ROOT / "scripts/kce-mcp.py", Path(__file__), source]
    hashes = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in names}
    assert original["failed"] == injection["failed"] == 0
    base, identifier = Path(original["fixture"]), injection["approved"]["id"]
    authority = PublicationAuthority(base / "vault", "synthetic-harness")
    grant = authority.lookup(identifier)
    assert grant is not None
    path = base / "vault" / grant.relative
    before = path.read_bytes()
    checks, records = {}, []
    async with Client(StdioServerParameters(**original["transport"]), mode="legacy", read_timeout_seconds=120) as client:
        async def call(name, arguments):
            result = await client.call_tool(name, arguments)
            payload = result.structured_content
            assert isinstance(payload, dict)
            serialized = json.dumps(result.model_dump(mode="json"))
            records.append(dict(tool=name, result=result.model_dump(mode="json")))
            return payload, serialized
        read, _ = await call("kb_read", dict(id=identifier))
        checks["warm-approved-read"] = read["ok"] and marker in read["data"]["content"]
        with (base / "kce014-external-preimage.bin").open("xb") as file:
            file.write(before)
        path.write_bytes(before+b"\nUNAPPROVED_EXTERNAL_EDIT_MUST_NOT_ESCAPE\n")
        for section in ("quick", "detail", "evidence", "full"):
            payload, serialized = await call("kb_read", dict(id=identifier, section=section))
            checks["external-edit-denied-"+section] = not payload["ok"] and all(marker not in serialized for marker in
                (marker, "UNAPPROVED_EXTERNAL_EDIT_MUST_NOT_ESCAPE"))
        searched, serialized = await call("kb_search", dict(query=marker))
        checks["external-edit-search-no-old-or-new-body"] = searched["ok"] and not searched["data"]["hits"] and "UNAPPROVED_EXTERNAL_EDIT_MUST_NOT_ESCAPE" not in serialized
        plan, _ = await call("cap_compose", dict(task="harnessproof"))
        checks["plan-before-capability-drift"] = plan["ok"] and bool(plan["data"]["plan_id"])
        skill = base / "capabilities/synthetic/SKILL.md"
        skill_before = skill.read_bytes()
        with (base / "kce014-skill-preimage.bin").open("xb") as file:
            file.write(skill_before)
        skill.write_bytes(skill_before+b"\nUNAPPROVED_CAPABILITY_EDIT_MUST_NOT_ESCAPE\n")
        description, serialized = await call("cap_describe", dict(plan_id=plan["data"]["plan_id"], capability_id="skill.synthetic", version="0.1.0"))
        checks["stale-plan-body-denied"] = not description["ok"] and all(marker not in serialized for marker in
            ("KCE012_CAPABILITY_PROOF", "UNAPPROVED_CAPABILITY_EDIT_MUST_NOT_ESCAPE"))
        discovered, _ = await call("cap_discover", dict(task="harnessproof"))
        checks["drifted-catalog-denied"] = not discovered["ok"]
        checks["external-edits-preserved-no-auto-rollback"] = path.read_bytes() != before and skill.read_bytes() != skill_before
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), checks=checks, records=records,
        source_files_sha256=hashes, source_unchanged=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == sha for p, sha in hashes.items()),
        original_note_sha256=hashlib.sha256(before).hexdigest(), original_skill_sha256=hashlib.sha256(skill_before).hexdigest(),
        failed=sum(not value for value in checks.values()), scope="同一实际stdio会话的四章节/搜索与能力计划漂移失效，保留外改和preimage，不重新批准；非断电/全Harness/云出口认证")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), checks=len(checks), failed=report["failed"])))
    assert report["failed"] == 0 and report["source_unchanged"]


if __name__ == "__main__":
    asyncio.run(main())
