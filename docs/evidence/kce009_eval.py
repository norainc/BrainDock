"""KCE-009 synthetic retrieval evaluation against the pinned Basic Memory MCP.

Run with the reviewed G0 Python and Docker runtime. This fixture's ReadGrant
list is a frozen test approval, not a PublicationAuthority integration test.
All generated records stay under runtime/kce009/eval-*/; never writes old evidence.
"""
import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
sys.path.insert(0, str(ROOT / "packages"))
from g0_linux_chain import container_args
from g0_run import ENV, RUNTIME
from mcp import Client, StdioServerParameters

from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.knowledge import KnowledgeAdapter, ReadGrant
from kce_core.observatory.events import validate_event
from kce_core.observatory.heat import HeatService
from kce_core.observatory.store import EventCollector, EventStore
from kce_core.router import KnowledgeRouter
from kce_core.wiki import WikiService

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
DOMAIN = "kce009-synthetic"
BUDGET_BYTES = 1500
TASK_FILE = "KCE-009-tasks.json"
GRANT_FILE = "KCE-009-grants.json"
REPORT_FILE = "KCE-009-eval-report.json"
DRIVER = ROOT / "docs/evidence/g0_bm_container_start.py"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def make_note(identifier, title, body, *, review_after="2027-12-01"):
    import yaml
    metadata = {
        "id": identifier, "title": title, "type": "concept", "domain": DOMAIN,
        "topics": ["synthetic-evaluation"], "scope": "public", "sensitivity": "public",
        "status": "verified", "confidence": "validated", "revision": 1,
        "created_at": "2026-12-01", "updated_at": "2026-12-01", "review_after": review_after,
        "summary": "Synthetic retrieval evaluation fixture.", "sources": ["SRC-KCE009-SYNTHETIC"],
        "related": [], "project_refs": [], "embed": False,
    }
    return "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False) + "---\n\n# " + title + "\n\n## Quick Knowledge\n" + body + "\n\n## Detailed Wiki\nSynthetic supporting detail for deterministic retrieval evaluation.\n"


def build_fixture(folder):
    vault = folder / "vault"
    published = vault / "published"
    published.mkdir(parents=True)
    grants = {}
    notes = {}
    for index in range(1000):
        identifier = f"KB-KCE009-{index + 1:04d}"
        if index < 10:
            kind, word = "hot", f"orchidquartz{index + 1:02d}"
        elif index < 20:
            kind, word = "warm", f"maplecomet{index + 1:02d}"
        elif index < 30:
            kind, word = "cold", f"velvetcopper{index + 1:02d}"
        elif index < 35:
            kind, word = "expired", f"fossilplanet{index + 1:02d}"
        else:
            kind, word = "unknown", f"archivepattern{index + 1:04d}"
        terms = [word]
        if index in (0, 1):
            terms += ["manycandidatemap", "triad signal"]
        if index == 29:
            terms += ["rarelantern" ]
        if index in (35, 36):
            terms += ["paradoxclaim", "triad signal"]
        body = "Synthetic finding for " + " ".join(terms) + "."
        if index == 35:
            body += " The claim is affirmative."
        elif index == 36:
            body += " The claim is negative."
        title = "Synthetic " + word
        review_after = "2026-11-30" if kind == "expired" else "2027-12-01"
        raw = make_note(identifier, title, body, review_after=review_after).encode("utf-8")
        relative = f"published/{identifier}.md"
        (vault / relative).write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        grants[identifier] = ReadGrant(DOMAIN, identifier, relative, 1, digest, 0, "synthetic-test-fixture-only")
        notes[identifier] = {"kind": kind, "term": word, "relative": relative}
    (vault / "inbox").mkdir()
    return vault, grants, notes


def fixed_tasks(notes):
    tasks = []
    for index in range(10):
        note = f"KB-KCE009-{index + 1:04d}"
        tasks.append({"label": f"hot-{index + 1:02d}", "query": notes[note]["term"], "expected": [note], "heat_group": "hot", "class": "positive"})
    for kind, count in (("warm", 5), ("cold", 5)):
        indices = range(10, 15) if kind == "warm" else range(20, 25)
        for offset, index in enumerate(indices, 1):
            note = f"KB-KCE009-{index + 1:04d}"
            tasks.append({"label": f"{kind}-{offset:02d}", "query": notes[note]["term"], "expected": [note], "heat_group": kind, "class": "positive"})
    for index in range(1, 6):
        tasks.append({"label": f"no-answer-{index:02d}", "query": f"absentnebula{index:02d}", "expected": [], "heat_group": "unknown", "class": "negative"})
    for index in range(30, 35):
        note = f"KB-KCE009-{index + 1:04d}"
        tasks.append({"label": f"expired-{index - 29:02d}", "query": notes[note]["term"], "expected": [], "heat_group": "unknown", "class": "negative", "stale_expected": note})
    tasks.extend([
        {"label": "multi-candidate", "query": "manycandidatemap", "expected": ["KB-KCE009-0001", "KB-KCE009-0002"], "heat_group": "hot", "class": "positive"},
        {"label": "rare-term", "query": "rarelantern", "expected": ["KB-KCE009-0030"], "heat_group": "cold", "class": "positive"},
        {"label": "conflicting-claims", "query": "paradoxclaim", "expected": ["KB-KCE009-0036", "KB-KCE009-0037"], "heat_group": "unknown", "class": "positive"},
    ])
    return tasks


def percentile(values, quantile):
    ordered = sorted(values)
    if not ordered:
        return None
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def rank_metrics(expected, observed):
    if not expected:
        return None, None
    relevant = set(expected)
    ranked = observed[:5]
    hits = len(relevant.intersection(ranked))
    dcg = sum(1 / math.log2(position + 2) for position, identifier in enumerate(ranked) if identifier in relevant)
    ideal = sum(1 / math.log2(position + 2) for position in range(min(5, len(relevant))))
    return hits / len(relevant), dcg / ideal if ideal else 0.0


async def baseline(backend, grants, task):
    start = time.perf_counter()
    search = await backend.search(task["query"])
    accepted, used = [], 0
    for relative in search["paths"][:5]:
        grant = next((item for item in grants.values() if item.relative == relative), None)
        if grant is None:
            continue
        payload = await backend.read(relative)
        size = len(payload["content"].encode("utf-8"))
        if used + size > BUDGET_BYTES:
            break
        used += size
        accepted.append(grant.id)
    return accepted, used, (time.perf_counter() - start) * 1000


def build_heat(folder, notes):
    root = folder / "observatory"
    root.mkdir()
    store = EventStore(root, DOMAIN, create=True, clock=lambda: NOW)
    collector = EventCollector(store)
    serial = 0
    for index, count in [(i, 8) for i in range(10)] + [(i, 2) for i in range(10, 20)]:
        identifier = f"KB-KCE009-{index + 1:04d}"
        for usage in range(count):
            serial += 1
            event = {"event_id": f"evt-kce009-{serial:05d}", "request_id": f"req-kce009-{serial:05d}",
                     "domain": DOMAIN, "harness": "synthetic-eval", "event_type": "knowledge.applied",
                     "asset_kind": "knowledge", "asset_id": identifier, "revision": "1",
                     "occurred_at": NOW.isoformat(), "evidence_kind": "observed", "result_code": "ok",
                     "latency_ms": None, "tokens_in": None, "tokens_out": None, "work_ref": None}
            store.append(validate_event(event, DOMAIN))
    heat = HeatService(store, DOMAIN)
    return store, collector, heat


async def evaluate(folder):
    vault, grants, notes = build_fixture(folder)
    tasks = fixed_tasks(notes)
    tasks_payload = {"created_before_execution": True, "domain": DOMAIN, "budget_bytes": BUDGET_BYTES, "tasks": tasks}
    write_json(folder / TASK_FILE, tasks_payload)
    task_hash = hashlib.sha256((folder / TASK_FILE).read_bytes()).hexdigest()
    # Fixed synthetic feedback and fixed as_of; no future events or model-generated labels.
    event_store, collector, heat = build_heat(folder, notes)
    context = {"fixture": str(folder), "scope": "Synthetic only"}
    args = container_args(context)
    args[-1:-1] = ["--mount", f"type=bind,src={DRIVER},dst=/driver.py,readonly",
                   "--env", "HOME=/state/home", "--env", "USERPROFILE=/state/home",
                   "--env", "APPDATA=/state/appdata", "--env", "LOCALAPPDATA=/state/localappdata"]
    policy_launcher = ("import os,sys; from pathlib import Path; "
        "from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS; "
        "policy=Path(os.environ['BASIC_MEMORY_CONFIG_DIR'])/'.bmignore'; "
        "policy.write_bytes(('\\n'.join(sorted(DEFAULT_IGNORE_PATTERNS|{'.knowledge/','inbox/'}))+'\\n').encode('utf-8')); "
        "os.execv(sys.executable,[sys.executable,'/driver.py'])")
    mcp_args = [*args, "python", "-c", policy_launcher]
    prep_args = container_args(context, prepare=True)
    prep_args[-1:-1] = ["--env", "HOME=/state/home", "--env", "USERPROFILE=/state/home"]
    prep = subprocess.run(["docker", *prep_args, "python", "-m", "basic_memory.cli.main", "project", "index", "main"],
                          env=ENV, capture_output=True, text=True, timeout=240)
    (folder / "KCE-009-prepare.stdout.txt").write_text(prep.stdout, encoding="utf-8")
    (folder / "KCE-009-prepare.stderr.txt").write_text(prep.stderr, encoding="utf-8")
    if prep.returncode:
        raise RuntimeError(f"synthetic BM indexing failed: {prep.returncode}")
    # BM 首次规范化在测试批准之前；冻结最终字节，不放宽实际输出比较。
    grants = {key: replace(grant, sha256=hashlib.sha256((vault / grant.relative).read_bytes()).hexdigest())
              for key, grant in grants.items()}
    write_json(folder / GRANT_FILE, [asdict(grant) for grant in grants.values()])
    # 1k 笔记的公开索引启动不计入请求性能；仍保留有界初始化超时。
    async with Client(StdioServerParameters(command="docker", args=mcp_args, env=ENV), mode="legacy", read_timeout_seconds=300) as client:
        backend = BasicMemoryMCP(client, project="main", timeout=30)
        adapter = KnowledgeAdapter(vault, DOMAIN, backend, grants.__getitem__)
        wiki = WikiService(adapter)
        router = KnowledgeRouter(wiki, heat=heat, collector=collector, clock=lambda: NOW)
        # Verify generated heat groups through the production derivation before measurements.
        heat_snapshot = heat.snapshot(as_of=NOW)
        heat_counts = {group: sum(1 for key, value in heat_snapshot.items()
                                  if notes[key[0]]["kind"] == group and value.known) for group in ("hot", "warm", "cold")}
        rounds = []
        for round_number in range(1, 4):
            outcomes = []
            for task in tasks:
                bm_ids, bm_bytes, bm_ms = await baseline(backend, grants, task)
                start = time.perf_counter()
                routed = await router.search(task["query"], top_k=5, budget_tokens=BUDGET_BYTES)
                kce_ms = (time.perf_counter() - start) * 1000
                kce_ids = [hit["id"] for hit in routed["hits"]]
                kce_bytes = sum(hit["tokens_estimate"] for hit in routed["hits"])
                bm_recall, bm_ndcg = rank_metrics(task["expected"], bm_ids)
                kce_recall, kce_ndcg = rank_metrics(task["expected"], kce_ids)
                outcomes.append({"label": task["label"], "class": task["class"], "heat_group": task["heat_group"],
                    "bm_ids": bm_ids, "kce_ids": kce_ids, "bm_content_bytes": bm_bytes, "kce_content_bytes": kce_bytes,
                    "bm_latency_ms": bm_ms, "kce_latency_ms": kce_ms, "bm_recall_at_5": bm_recall,
                    "kce_recall_at_5": kce_recall, "bm_ndcg_at_5": bm_ndcg, "kce_ndcg_at_5": kce_ndcg,
                    "bm_correct_rejection": task["class"] == "negative" and not bm_ids,
                    "kce_correct_rejection": task["class"] == "negative" and not kce_ids,
                    "kce_reason": routed["reason"], "kce_degraded": routed["degraded"]})
            rounds.append({"round": round_number, "tasks": outcomes})

    def aggregate(system, predicate):
        rows = [row for round_data in rounds for row in round_data["tasks"] if predicate(row)]
        latencies = [row[f"{system}_latency_ms"] for row in rows]
        recalls = [row[f"{system}_recall_at_5"] for row in rows if row[f"{system}_recall_at_5"] is not None]
        ndcgs = [row[f"{system}_ndcg_at_5"] for row in rows if row[f"{system}_ndcg_at_5"] is not None]
        return {"sample_count": len(rows), "latency_p50_ms": percentile(latencies, .50), "latency_p95_ms": percentile(latencies, .95),
                "recall_at_5_mean": statistics.mean(recalls) if recalls else None,
                "ndcg_at_5_mean": statistics.mean(ndcgs) if ndcgs else None}

    report = {"task": "KCE-009", "verified_at": datetime.now(timezone.utc).isoformat(),
        "task_manifest": TASK_FILE, "task_sha256": task_hash, "task_count": len(tasks),
        "grant_fixture": GRANT_FILE, "grant_is_publication_validation": False,
        "runtime_fixture": str(folder), "synthetic_note_count": 1000, "fixed_as_of": NOW.isoformat(),
        "fixed_heat_known_counts": heat_counts, "heat_capture_events": collector.recorded_count,
        "budget_bytes": BUDGET_BYTES, "budget_method": "utf8_bytes_upper_bound; not model tokens",
        "systems": ["actual pinned BasicMemoryMCP bm_search+bm_read", "KnowledgeAdapter+WikiService+KnowledgeRouter"],
        "metrics": {system: {
            "positive_all": aggregate(system, lambda r: r["class"] == "positive"),
            "hot": aggregate(system, lambda r: r["heat_group"] == "hot"),
            "warm": aggregate(system, lambda r: r["heat_group"] == "warm"),
            "cold": aggregate(system, lambda r: r["heat_group"] == "cold"),
            "negative_rejection": {"sample_count": sum(1 for rd in rounds for r in rd["tasks"] if r["class"] == "negative"),
                                    "correct_rejections": sum(1 for rd in rounds for r in rd["tasks"] if r["class"] == "negative" and r[f"{system}_correct_rejection"])}
        } for system in ("bm", "kce")},
        "latency_by_round_and_heat": {system: [
            {"round": round_data["round"], "heat_group": group, "sample_count": len(values),
             "latency_p50_ms": percentile(values, .50), "latency_p95_ms": percentile(values, .95)}
            for round_data in rounds for group in ("hot", "warm", "cold", "unknown", "all")
            for values in [[row[f"{system}_latency_ms"] for row in round_data["tasks"]
                            if group == "all" or row["heat_group"] == group]]
        ] for system in ("bm", "kce")},
        "rounds": rounds,
        "limitations": ["Synthetic frozen ReadGrant fixtures are not PublicationAuthority or actual publication integration validation.",
            "No real model, human task-quality, or measured model-token data; complete A06 and A12 remain unverified.",
            "Latency covers sequential search and bounded reads on this host; no harness concurrency or production workload claim.",
            "Every pair runs BM first then KCE; KCE can benefit from query/file caches. Relative latency is not an unbiased comparison; OS caches are not flushed.",
            "Byte budget is conservative UTF-8 content size, not tokenizer measurement."],
    }
    write_json(folder / REPORT_FILE, report)
    print(json.dumps({"task_count": len(tasks), "task_sha256": task_hash, "report": str(folder / REPORT_FILE),
                      "metrics": report["metrics"], "limitations": report["limitations"]}, ensure_ascii=False, indent=2))


def main():
    base = ROOT / "runtime/kce009"
    base.mkdir(parents=True, exist_ok=True)
    folder = base / ("eval-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    folder.mkdir()
    asyncio.run(evaluate(folder))


if __name__ == "__main__":
    main()
