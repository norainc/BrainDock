"""在全新合成夹具重放既有实际stdio负测，并透明记录调用延迟。"""
import json
from pathlib import Path
import runpy
import sys
import time

from mcp import Client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
suffix = sys.argv[1] if len(sys.argv) > 1 else "initial-20261202"
assert suffix.replace("-", "").isalnum()
destination = ROOT / f"docs/evidence/KCE-014-live-{suffix}.json"
timings = ROOT / f"docs/evidence/KCE-014-live-{suffix}-timings.jsonl"
assert not destination.exists() and not timings.exists()
original = Client.call_tool


async def measured(self, name, arguments=None, *args, **kwargs):
    start = time.perf_counter()
    result = await original(self, name, arguments, *args, **kwargs)
    with timings.open("a", encoding="utf-8") as file:
        file.write(json.dumps(dict(tool=name, latency_ms=(time.perf_counter()-start)*1000,
                                   is_error=result.is_error))+"\n")
    return result


Client.call_tool = measured
sys.argv = ["kce012_live.py", destination.name]
runpy.run_path(str(ROOT / "docs/evidence/kce012_live.py"), run_name="__main__")
