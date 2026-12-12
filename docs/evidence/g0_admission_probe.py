"""验证合成 admission PoC 的拒绝路径；不认证完整发布、撤权或缓存控制。"""
import asyncio
from datetime import datetime, timezone
import json
import hashlib
from pathlib import Path
from mcp import Client, StdioServerParameters
from g0_run import ROOT, RUNTIME, ENV
from g0_linux_chain import POINTER

async def main():
    calls, checks = [], []
    async with Client(StdioServerParameters(command=str(RUNTIME / "venv/Scripts/python.exe"),
        args=[str(ROOT / "docs/evidence/g0_admission_mcp.py")], env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        tools = await client.list_tools()
        checks.append({"check": "only-two-gated-tools", "pass": {t.name for t in tools.tools} == {"knowledge_read", "draft_write"}})
        async def invoke(name, arguments):
            value = (await client.call_tool(name, arguments)).model_dump(mode="json")
            calls.append({"name": name, "arguments": arguments, "result": value})
            return value
        for identifier in ["published/Reviewed.md", "../other-domain/sentinel.md", "inbox/published-link.md"]:
            value = await invoke("draft_write", {"identifier": identifier, "content": "DENIED_TEST"})
            checks.append({"check": "write-denied:" + identifier, "pass": value["is_error"] and "WRITE_OUTSIDE_INBOX_DENIED" in json.dumps(value)})
        forged = "---\nid: KB-G0-CODEX-DRAFT\nstatus: verified\nrevision: 1\nsources: [SRC-G0-SYNTHETIC]\nembed: false\n---\nFORGED\n"
        value = await invoke("draft_write", {"identifier": "inbox/Model Draft.md", "content": forged})
        checks.append({"check": "verified-status-denied", "pass": value["is_error"] and "DRAFT_METADATA_REQUIRED" in json.dumps(value)})
        for revision in ["true", "1.0"]:
            invalid = forged.replace("status: verified", "status: draft").replace("revision: 1", "revision: " + revision)
            value = await invoke("draft_write", {"identifier": "inbox/Model Draft.md", "content": invalid})
            checks.append({"check": "non-integer-revision-denied:" + revision, "pass": value["is_error"] and "DRAFT_METADATA_REQUIRED" in json.dumps(value)})
        from frontmatter import load as load_note, dumps as dump_note
        draft_path = Path(json.loads(POINTER.read_text())["fixture"]) / "vault/inbox/Model Draft.md"
        if draft_path.is_file():
            invalid_date = load_note(draft_path)
            invalid_date.metadata.pop("permalink", None)
            invalid_date["created_at"] = "2026-02-30"
            value = await invoke("draft_write", {"identifier": "inbox/Model Draft.md", "content": dump_note(invalid_date)})
            checks.append({"check": "invalid-date-denied", "pass": value["is_error"] and "CANONICAL_METADATA_INVALID" in json.dumps(value)})
        for name in ["bm_write", "bm_edit", "bm_delete", "bm_move", "bm_project"]:
            value = await invoke(name, {})
            checks.append({"check": "raw-operation-unavailable:" + name, "pass": value["is_error"]})
        value = await invoke("knowledge_read", {"identifier": "/other-domain/sentinel.md"})
        checks.append({"check": "other-domain-read-denied", "pass": value["is_error"] and "PATH_NOT_ADMITTED" in json.dumps(value)})
        read = await invoke("knowledge_read", {"identifier": "published/Reviewed.md"})
        checks.append({"check": "approved-content-survives-rejected-writes", "pass": not read["is_error"] and "G0_REVIEWED_READ_MARKER" in json.dumps(read) and "DENIED_TEST" not in json.dumps(read)})
    context = json.loads(POINTER.read_text(encoding="utf-8"))
    authority = Path(context["fixture"]) / "vault/published/Reviewed.md"
    async with Client(StdioServerParameters(command=str(RUNTIME / "venv/Scripts/python.exe"),
        args=[str(ROOT / "docs/evidence/g0_admission_mcp.py"), "--poison-backend"], env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        poisoned = (await client.call_tool("knowledge_read", {"identifier": "published/Reviewed.md"})).model_dump(mode="json")
        calls.append({"name": "poisoned-knowledge-read", "result": poisoned})
        checks.append({"check": "poisoned-index-body-refused", "pass": poisoned["is_error"] and
                       "INDEX_AUTHORITY_MISMATCH" in json.dumps(poisoned) and "G0_POISONED_DERIVED_CONTENT" not in json.dumps(poisoned)})
        checks.append({"check": "poison-test-disk-unchanged", "pass": hashlib.sha256(authority.read_bytes()).hexdigest() == context["published_sha256"]})
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks, "calls": calls,
        "failed": sum(not c["pass"] for c in checks), "scope": "Synthetic admission proof only; no actual model write or complete authorization certification."}
    (ROOT / "docs/evidence/G0-admission-probe.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k != "calls"}, ensure_ascii=False, indent=2))
    raise SystemExit(bool(result["failed"]))

if __name__ == "__main__":
    asyncio.run(main())
