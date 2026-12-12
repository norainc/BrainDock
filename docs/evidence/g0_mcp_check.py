"""Probe real stdio MCP; tool bytes are not model token usage."""
import asyncio
import json
from pathlib import Path
from mcp import Client, StdioServerParameters
from g0_run import ROOT, RUNTIME, ENV

async def probe():
    python = str(RUNTIME / "venv" / "Scripts" / "python.exe")
    records = {}
    for mode in ["full", "proxy"]:
        args = [str(ROOT / "docs" / "evidence" / "g0_dummy_mcp.py")]
        if mode == "proxy":
            args.append("--proxy")
        async with Client(StdioServerParameters(command=python, args=args, env=ENV), read_timeout_seconds=20) as client:
            listed = await client.list_tools()
            records[mode] = {"tools": listed.model_dump(mode="json"), "tool_count": len(listed.tools),
                             "schema_json_bytes": len(listed.model_dump_json().encode())}
            if mode == "proxy":
                for name, arguments in [("discover", {"query": "dummy_00"}), ("describe", {"name": "dummy_00"}),
                                        ("execute", {"name": "dummy_00", "value": 1}), ("execute", {"name": "shell", "value": 1}),
                                        ("execute", {"name": "dummy_00", "value": {"bad": True}})]:
                    result = await client.call_tool(name, arguments)
                    records[mode].setdefault("calls", []).append({"name": name, "arguments": arguments, "result": result.model_dump(mode="json")})
    try:
        async with Client(StdioServerParameters(command=str(RUNTIME / "venv" / "Scripts" / "bm.exe"),
                          args=["mcp", "--project", "g0"], env=ENV), read_timeout_seconds=30) as client:
            listed = await client.list_tools()
            records["bm"] = {"tools": listed.model_dump(mode="json"), "tool_count": len(listed.tools)}
            result = await client.call_tool("bm_read", {"identifier": "g0.md", "section": "Quick Knowledge", "project": "g0"})
            records["bm"]["read"] = result.model_dump(mode="json")
    except Exception as exc:
        records["bm"] = {"error": str(exc), "type": type(exc).__name__}
    records["scope"] = "Real SDK stdio calls; no Harness/model requests, token savings or production proxy security verified."
    (ROOT / "docs" / "evidence" / "G0-mcp.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: {n:v for n,v in value.items() if n not in ['tools','calls','read']} if isinstance(value,dict) else value for k,value in records.items()},ensure_ascii=False))

if __name__ == "__main__":
    asyncio.run(probe())
