"""完整1k批准热请求的函数级诊断；额外开销不用于p95验收。"""
import asyncio
import cProfile
import hashlib
import io
import json
from pathlib import Path
import pstats
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce_core.harness import load_gateway
from kce014_full_authority_import import checked


async def main():
    base = checked(Path(sys.argv[1]))
    assert base.parent == ROOT / "runtime/kce014" and base.name.startswith("authority-full-eval-")
    phase = sys.argv[2]
    assert phase.replace("-", "").isalnum()
    output = ROOT / ("docs/evidence/KCE-014-full-profile-"+phase+"-20261203.json")
    assert not output.exists()
    controls = [base / name for name in ("frozen.json", "tasks.json", "deployment.yaml", "deployment.harness.json",
                "vault/.knowledge/publications.json", "vault/.knowledge/review-policy.json")]
    sources = list((ROOT / "packages/kce_core").rglob("*.py"))+list((ROOT / "specs").glob("*.json"))
    sources += [ROOT / "scripts/kce-mcp.py", Path(__file__)]
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources+controls}
    tasks = json.loads((base / "tasks.json").read_bytes())["tasks"]
    if len(sys.argv) > 3:
        matches = [task for task in tasks if task['label'] == sys.argv[3]]
        assert len(matches) == 1
        task = matches[0]
    else:
        task = tasks[0]
    gateway = load_gateway(base / "deployment.yaml")
    args = dict(query=task["query"], top_k=5, budget_bytes=1500)
    async with gateway.router.adapter.backend.connect() as backend:
        gateway.router.adapter.backend = backend
        await backend.ready()
        gateway.prepare_observatory()
        warmup = await gateway.call("kb_search", args)
        assert warmup["ok"]
        profile = cProfile.Profile()
        enabled = not phase.endswith("-native")
        if enabled:
            profile.enable()
        started = time.perf_counter()
        result = await gateway.call("kb_search", args)
        elapsed = (time.perf_counter()-started)*1000
        if enabled:
            profile.disable()
        assert result["ok"]
    stream = io.StringIO()
    if enabled:
        pstats.Stats(profile, stream=stream).sort_stats("cumulative").print_stats(40)
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == value for p,value in before.items())
    record = dict(fixture=str(base), phase=phase, task_label=task["label"], latency_ms=elapsed,
                  hit_ids=[hit["id"] for hit in result["data"]["hits"]], expected_ids=task["expected"],
                  profile=stream.getvalue(), source_and_control_sha256=before, input_unchanged=True,
                  profile_enabled=enabled,
                  scope="actual same gateway and BM process; ready and one warmup; cProfile overhead included when enabled; one task only, not p95/model/Token acceptance")
    with output.open("x", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(output), latency_ms=elapsed, profile=stream.getvalue())), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
