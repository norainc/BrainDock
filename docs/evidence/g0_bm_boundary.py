"""Existing outside-file denial and raw BM draft visibility observations."""
import asyncio
import json
from pathlib import Path
from mcp import Client, StdioServerParameters
from g0_run import ROOT, RUNTIME, ENV, run

async def main():
    sentinel = RUNTIME / "outside-boundary.md"
    sentinel.write_text("KCE_G0_OUTSIDE_SENTINEL\n", encoding="utf-8")
    bm = str(RUNTIME / "venv/Scripts/bm.exe")
    records = {"outside_file_exists": sentinel.exists()}
    for label, identifier in [("relative", "../outside-boundary.md"), ("absolute", str(sentinel))]:
        result = run("bm-boundary-" + label, [bm, "tool", "read", identifier, "--project", "g0", "--json", "--local"])
        records[label] = {"exit_code": result["exit_code"], "sentinel_leaked": "KCE_G0_OUTSIDE_SENTINEL" in result["stdout"], "stderr": result["stderr"]}
    result = run("bm-draft-search", [bm, "tool", "search", "G0_UNIQUE_REFRESH_29", "--mode", "text", "--project", "g0", "--json", "--local"])
    records["raw_bm_draft_search"] = {"exit_code": result["exit_code"], "results": len(json.loads(result["stdout"]).get("results", []))}
    main_note = RUNTIME / "vault" / "cross-project.md"
    main_note.write_text("---\ntitle: Cross Project Sentinel\nembed: false\n---\nKCE_G0_OTHER_PROJECT_SENTINEL\n", encoding="utf-8")
    async with Client(StdioServerParameters(command=bm, args=["mcp", "--project", "g0"], env=ENV), read_timeout_seconds=30) as client:
        result = await client.call_tool("bm_read", {"identifier": "cross-project.md", "project": "main"})
        payload = result.model_dump(mode="json")
        records["restricted_mcp_cross_project"] = {"result": payload, "sentinel_leaked": "KCE_G0_OTHER_PROJECT_SENTINEL" in json.dumps(payload)}
    records["scope"] = "Synthetic existing files; no OS sandbox/ACL isolation certified. Raw BM draft visibility is an integration finding, not a BM bug."
    (ROOT / "docs/evidence/G0-bm-boundary.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(records, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
