"""公开BM只读项目就绪探测，区分启动与首个业务调用成本。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI


async def main():
    base = ROOT / "runtime/kce014/authority-eval-20261202T070644"
    frozen = json.loads((base / "frozen.json").read_bytes())
    tasks = json.loads((base / "tasks.json").read_bytes())["tasks"]
    records = []
    phase = sys.argv[1] if len(sys.argv) > 1 else "list"
    assert phase in ("list", "recent")
    destination = ROOT / ("docs/evidence/KCE-014-readiness-probe-20261202.json" if phase == "list"
        else "docs/evidence/KCE-014-readiness-probe-recent-20261202.json")
    assert not destination.exists()
    for mode in ("no-probe", "project-"+phase):
        backend = BasicMemoryCLI(base / "vault", base / "runtime/bm")
        start = time.perf_counter()
        async with backend.connect() as client:
            record = dict(mode=mode, connect_ms=(time.perf_counter()-start)*1000)
            if mode != "no-probe":
                start = time.perf_counter()
                arguments = dict(command=phase)
                if phase == "recent":
                    arguments.update(since="1d", items=["note"], page=1, page_size=1)
                result = await client._call("bm_project", arguments)
                record["readiness_ms"] = (time.perf_counter()-start)*1000
                record["readiness_payload_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
                record["readiness_fields"] = sorted(result)
            for number in (1, 2):
                start = time.perf_counter()
                result = await client.search(tasks[0]["query"])
                record[f"search_{number}_ms"] = (time.perf_counter()-start)*1000
                record[f"search_{number}_path_count"] = len(result["paths"])
            records.append(record)
    unchanged = all(hashlib.sha256((base / name).read_bytes()).hexdigest() == digest for name, digest in frozen["dataset"].items())
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), records=records, input_unchanged=unchanged,
        scope="两个独立BM子进程/同冻结1k本地profile，仅公开只读list与两次search；不是模型或A06三轮，不清OS缓存，无生产启动改动")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(report))
    assert unchanged


if __name__ == "__main__":
    asyncio.run(main())
