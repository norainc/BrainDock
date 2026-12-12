"""Reproduce BM handshake behavior without a model or Codex."""
import asyncio
import json
from mcp import Client, StdioServerParameters
from g0_run import ROOT, RUNTIME, ENV

async def main():
    env = dict(ENV)
    env.update(BASIC_MEMORY_CONFIG_DIR=str(RUNTIME / "obsidian-loop/bm-c"),
               BASIC_MEMORY_HOME=str(RUNTIME / "obsidian-loop/vault-c"), BASIC_MEMORY_AUTO_UPDATE="false")
    output = []
    for mode in ["legacy", "auto"]:
        try:
            async with Client(StdioServerParameters(command=str(RUNTIME / "venv/Scripts/bm.exe"),
                              args=["mcp", "--project", "main"], env=env), mode=mode, read_timeout_seconds=20) as client:
                result = await client.list_tools()
                output.append({"mode": mode, "ok": True, "tool_count": len(result.tools)})
        except Exception as exc:
            output.append({"mode": mode, "ok": False, "error": str(exc), "type": type(exc).__name__})
    (ROOT / "docs/evidence/G0-bm-legacy.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False))

asyncio.run(main())
