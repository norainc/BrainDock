"""合成stdio fixture的启动/列举轨迹；不记录参数或模型prompt。"""
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce014_many_tools import SyntheticTools

trace = Path(sys.argv[1]).absolute()
assert trace.name == "mcp-startup.jsonl" and trace.parent.resolve().is_relative_to((ROOT / "runtime/kce014").resolve())
assert not trace.is_symlink() and not trace.is_junction()


def record(value):
    assert not trace.exists() or trace.stat().st_size < 65536
    with trace.open("a", encoding="utf-8") as file:
        file.write(json.dumps(value)+"\n")


class TracedTools(SyntheticTools):
    async def list_tools(self):
        tools = await super().list_tools()
        record(dict(method="tools/list", count=len(tools)))
        return tools

    async def call_tool(self, name, arguments, context=None):
        record(dict(method="tools/call", synthetic_name=name if name in {f"synthetic_{i:03d}" for i in range(100)} else "OTHER"))
        return await super().call_tool(name, arguments, context)


if __name__ == "__main__":
    record(dict(stage="process-started"))
    asyncio.run(TracedTools("KCE014 schema-only synthetic fixture").run_stdio_async())
