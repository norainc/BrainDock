"""完整网关热检索诊断：只存函数耗时，不存模型/查询原文/正文。"""
import asyncio
import cProfile
import io
import json
from pathlib import Path
import pstats
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.harness import load_gateway


async def main():
    base = Path(sys.argv[1]).absolute()
    assert base.parent == ROOT / "runtime/kce014" and base.name.startswith("authority-eval-")
    phase = sys.argv[2] if len(sys.argv) > 2 else "schema-cache"
    assert phase.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-gateway-profile-"+phase+"-20261202.json")
    assert not destination.exists()
    warmups = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    assert warmups in (0, 1)
    load_start = time.perf_counter()
    gateway = load_gateway(base / "deployment.yaml")
    load_ms = (time.perf_counter()-load_start)*1000
    connect_start = time.perf_counter()
    async with gateway.router.adapter.backend.connect() as backend:
        connect_ms = (time.perf_counter()-connect_start)*1000
        gateway.router.adapter.backend = backend
        for _ in range(warmups):
            await gateway.call("kb_search", dict(query="manycandidatemap"))
        profile = cProfile.Profile()
        profile.enable()
        start = time.perf_counter()
        result = await gateway.call("kb_search", dict(query="manycandidatemap"))
        elapsed = (time.perf_counter()-start)*1000
        profile.disable()
    assert result["ok"] and len(result["data"]["hits"]) == 2
    stream = io.StringIO()
    pstats.Stats(profile, stream=stream).sort_stats("cumulative").print_stats(30)
    record = dict(fixture=str(base), latency_ms=elapsed, profile=stream.getvalue(), warmups=warmups,
        load_ms=load_ms, connect_ms=connect_ms,
        scope="两命中热检索诊断，包含cProfile额外开销；不是计时门槛或完整模型端到端结论")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False, indent=2)
    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
