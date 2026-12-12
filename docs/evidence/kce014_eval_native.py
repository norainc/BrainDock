"""原33任务/1k笔记Windows本地公开BM+Router复验；不把排名当模型质量。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
sys.path.insert(0, str(ROOT / "packages"))
from kce009_eval import baseline, build_heat, percentile, rank_metrics, NOW, DOMAIN, BUDGET_BYTES
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.knowledge import KnowledgeAdapter, ReadGrant
from kce_core.router import KnowledgeRouter
from kce_core.wiki import WikiService


async def main():
    fixture = ROOT / "runtime/kce014/native-20261202T060118"
    historical = ROOT / "runtime/kce009/eval-20261201T084549"
    frozen = json.loads((ROOT / "docs/evidence/KCE-014-frozen-input-20261202.json").read_text(encoding="utf-8"))
    for name, digest in frozen["notes"].items():
        assert hashlib.sha256((fixture / name).read_bytes()).hexdigest() == digest, name
    raw_tasks = (historical / "KCE-009-tasks.json").read_bytes()
    assert hashlib.sha256(raw_tasks).hexdigest() == frozen["tasks_sha256"]
    tasks = json.loads(raw_tasks)["tasks"]
    grants = {row["id"]: ReadGrant(**row) for row in json.loads((historical / "KCE-009-grants.json").read_bytes())}
    output = ROOT / "runtime/kce014" / ("eval-native-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    output.mkdir()
    notes = {identifier: dict(kind="hot" if i < 10 else "warm" if i < 20 else "cold" if i < 30 else "unknown")
             for i, identifier in enumerate(sorted(grants))}
    store, collector, heat = build_heat(output, notes)
    connector = BasicMemoryCLI(fixture / "vault", output / "bm", index_timeout_seconds=600)
    cold_start = time.perf_counter()
    await connector.index()
    rounds = []
    async with connector.connect() as backend:
        startup_ms = (time.perf_counter()-cold_start)*1000
        adapter = KnowledgeAdapter(fixture / "vault", DOMAIN, backend, grants.__getitem__)
        router = KnowledgeRouter(WikiService(adapter), heat=heat, collector=collector, clock=lambda: NOW)
        for round_number in range(1, 4):
            rows = []
            for index, task in enumerate(tasks):
                order = ["bm", "kce"] if (index + round_number) % 2 else ["kce", "bm"]
                row = dict(label=task["label"], heat_group=task["heat_group"], task_class=task["class"], order=order)
                for system in order:
                    if system == "bm":
                        identifiers, size, milliseconds = await baseline(backend, grants, task)
                    else:
                        start = time.perf_counter()
                        result = await router.search(task["query"], top_k=5, budget_tokens=BUDGET_BYTES)
                        milliseconds = (time.perf_counter()-start)*1000
                        identifiers = [hit["id"] for hit in result["hits"]]
                        size = sum(hit["tokens_estimate"] for hit in result["hits"])
                        row["kce_reason"] = result["reason"]
                    recall, ndcg = rank_metrics(task["expected"], identifiers)
                    row.update({system+"_ids": identifiers, system+"_content_bytes": size,
                                system+"_latency_ms": milliseconds, system+"_recall_at_5": recall,
                                system+"_ndcg_at_5": ndcg})
                rows.append(row)
                with (output / "rows.jsonl").open("a", encoding="utf-8") as file:
                    file.write(json.dumps(dict(round=round_number, **row), ensure_ascii=False)+"\n")
            rounds.append(dict(round=round_number, tasks=rows))
            print(json.dumps(dict(round=round_number, full_p95_ms=percentile([r["kce_latency_ms"] for r in rows], .95),
                                  hot_p95_ms=percentile([r["kce_latency_ms"] for r in rows if r["heat_group"] == "hot"], .95))), flush=True)
    unchanged = all(hashlib.sha256((fixture/name).read_bytes()).hexdigest() == digest for name, digest in frozen["notes"].items())
    report = dict(task="KCE-014", platform="Windows native files + persistent public BasicMemoryMCP",
        fixture=str(fixture), tasks_sha256=frozen["tasks_sha256"], note_count=1000, task_count=33,
        fixed_as_of=NOW.isoformat(), budget_bytes=BUDGET_BYTES, unchanged=unchanged, rounds=rounds, cold_index_and_connection_ms=startup_ms,
        limitations=["冻结ReadGrant测试夹具，不等于真实发布/OS身份认证", "无模型回答、人工质量或真实Token；A06/A12整项未通过",
                     "交错baseline/KCE顺序；未清空OS缓存；本地Windows路径不是旧Docker bind路径环境"])
    with (output / "report.json").open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(output / "report.json"), unchanged=unchanged)), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
