"""追加真实PublicationAuthority/完整stdio的1k基准；不替换原33任务失败。"""
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import capability_snapshot
from kce_core.harness import TOOL_SCHEMAS
from kce_core.knowledge import parse_note
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce009_eval import percentile, rank_metrics
from mcp import Client, StdioServerParameters
from g0_run import ENV

DOMAIN = "kce014-authority-eval"


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


async def prepare():
    original = ROOT / "runtime/kce009/eval-20261201T084549"
    frozen = json.loads((ROOT / "docs/evidence/KCE-014-frozen-input-20261202.json").read_bytes())
    raw_tasks = (original / "KCE-009-tasks.json").read_bytes()
    assert hashlib.sha256(raw_tasks).hexdigest() == frozen["tasks_sha256"]
    tasks = json.loads(raw_tasks)["tasks"]
    required = {identifier for task in tasks for identifier in task["expected"]}
    required |= {task["stale_expected"] for task in tasks if "stale_expected" in task}
    required |= {f"KB-KCE009-{index:04d}" for index in range(11, 21)}
    assert len(required) == 33 and len(tasks) == 33
    base = ROOT / "runtime/kce014" / ("authority-eval-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    for name in ("vault/inbox", "vault/wiki", "runtime", "capabilities", "consumer"):
        (base / name).mkdir(parents=True)
    # 只在索引中放1k笔记；33份出版preimage及审计目录另行保留、从BM索引排除。
    save(base / "preparation-protocol.json", dict(original_tasks_sha256=frozen["tasks_sha256"],
        queries_labels_and_facts="unchanged; only official publication UUID/metadata mapping and approved-vs-draft state differ",
        note_count=1000, official_approved=33, unapproved=967, rounds=3, budget_bytes=1500,
        hot_p95_ms=500, full_p95_ms=1500, quality_drop_max_pp=5,
        scope="新增真实批准接口基准；不覆盖原冻结ReadGrant夹具或Docker bind Fail；合成受信审批不冒充真人/Windows多身份"))
    authority = PublicationAuthority.bootstrap(base / "vault", DOMAIN)
    backend = BasicMemoryCLI(base / "vault", base / "runtime/bm-baseline", index_timeout_seconds=600)
    mapping, approvals = {}, {}
    async with backend.connect() as connected:
        for index, identifier in enumerate(sorted(required), 1):
            source = original / "vault/published" / (identifier+".md")
            assert hashlib.sha256(source.read_bytes()).hexdigest() == frozen["notes"][source.relative_to(original).as_posix()]
            metadata, body = parse_note(source.read_text(encoding="utf-8"))
            metadata.pop("permalink", None)
            metadata["status"] = "draft"
            draft = "---\n"+yaml.safe_dump(metadata, allow_unicode=True)+"---\n"+body
            (base / "vault/inbox" / (identifier+".md")).write_text(draft, encoding="utf-8", newline="\n")
            candidate = await asyncio.to_thread(authority.prepare, "inbox/"+identifier+".md", "wiki/"+identifier+".md", normalizer=backend.normalize)
            approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=connected)
            mapping[identifier], approvals[identifier] = approved["id"], approved
            save(base / f"publication-{index:02d}.json", dict(original_id=identifier, approved=approved))
            print(json.dumps(dict(stage="official-publication", completed=index, total=33)), flush=True)
    for source in sorted((original / "vault/published").glob("*.md")):
        identifier = source.stem
        if identifier in required:
            continue
        metadata, body = parse_note(source.read_text(encoding="utf-8"))
        metadata["status"] = "draft"
        (base / "vault/wiki" / source.name).write_text("---\n"+yaml.safe_dump(metadata, allow_unicode=True)+"---\n"+body, encoding="utf-8", newline="\n")
    replay = json.loads((ROOT / "docs/evidence/KCE-014-recovery-replay-20261202.json").read_bytes())
    assert replay["failed"] == 0
    cap_source = Path(replay["fixture"]) / "valid-cap-unsealed/snapshot/capability"
    for path in sorted(cap_source.rglob("*")):
        if path.is_file():
            target = base / "capabilities" / path.relative_to(cap_source)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
    deployment = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
    deployment.update(domain_id=DOMAIN, knowledge_root="vault", capability_root="capabilities", runtime_root="runtime")
    deployment["network"]["allowed_model_providers"] = ["openai"]
    (base / "deployment.yaml").write_text(yaml.safe_dump(deployment), encoding="utf-8")
    cap_policy = dict(domain_id=DOMAIN, harness="codex", harness_version="sdk-fixture-2.3.0", model_provider=None,
        allowed_model_providers=["openai"], permissions=dict(filesystem="none", network=False, database="none"),
        approved_capabilities={}, allowed_licenses=["MIT"], access_epoch=1)
    save(base / "deployment.harness.json", dict(version=1, domain_id=DOMAIN, harness="codex", harness_version="sdk-fixture-2.3.0",
        model_provider=None, allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope="public",
        capability_source_sha256=capability_snapshot(base / "capabilities"), capability_policy=cap_policy))
    # 出版只用33笔记降低准备工作量；最终两套公开索引均真实重建全部1k，同样本分别计时。
    await backend.index()
    await BasicMemoryCLI(base / "vault", base / "runtime/bm", index_timeout_seconds=600).index()
    assert len(list((base / "vault/wiki").glob("*.md"))) == 1000
    mapped = []
    for task in tasks:
        row = task | dict(expected=[mapping[identifier] for identifier in task["expected"]])
        if "stale_expected" in row:
            row["stale_expected"] = mapping[row["stale_expected"]]
        mapped.append(row)
    save(base / "tasks.json", dict(original_tasks_sha256=frozen["tasks_sha256"], tasks=mapped, id_mapping=mapping))
    store = EventStore(base / "runtime", DOMAIN, create=True)
    now = datetime.now(timezone.utc).isoformat()
    count = 0
    for index in range(1, 21):
        for serial in range(8 if index <= 10 else 2):
            count += 1
            store.append(dict(event_id=f"evt-authority-{count}", request_id=f"req-authority-{count}", domain=DOMAIN,
                harness="synthetic-evaluation", event_type="knowledge.applied", asset_kind="knowledge",
                asset_id=mapping[f"KB-KCE009-{index:04d}"], revision="1", occurred_at=now, evidence_kind="observed", result_code="ok"))
    dataset = {p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((base / "vault/wiki").glob("*.md"))}
    save(base / "frozen.json", dict(verified_at=datetime.now(timezone.utc).isoformat(), dataset=dataset, approvals=approvals,
        tasks_sha256=hashlib.sha256((base / "tasks.json").read_bytes()).hexdigest(), heat_events=count,
        capability_snapshot=capability_snapshot(base / "capabilities"), scope="数据和标签在计时前冻结；实际受信合成审批，未做真人或生产身份认证"))
    print(json.dumps(dict(stage="prepared", fixture=str(base), approved=33, indexed=1000)), flush=True)


async def benchmark(base, phase="before"):
    base = Path(base).absolute()
    assert base.parent == ROOT / "runtime/kce014" and base.name.startswith("authority-eval-")
    assert phase.replace("-", "").isalnum()
    report_name = "benchmark.json" if phase == "before" else "benchmark-"+phase+".json"
    rows_name = "benchmark-rows.jsonl" if phase == "before" else "benchmark-rows-"+phase+".jsonl"
    assert not (base / report_name).exists() and not (base / rows_name).exists()
    code_names = [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / "packages/kce_core").rglob("*.py"))]
    code_names += [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / "specs").glob("*.json"))]
    code_names += ["scripts/kce-mcp.py", "docs/evidence/kce014_authority_eval.py"]
    code_before = {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in code_names}
    frozen = json.loads((base / "frozen.json").read_bytes())
    assert capability_snapshot(base / "capabilities") == frozen["capability_snapshot"]
    control_names = ("deployment.yaml", "deployment.harness.json", "vault/.knowledge/review-policy.json", "vault/.knowledge/publications.json")
    control_before = {name: hashlib.sha256((base / name).read_bytes()).hexdigest() for name in control_names}
    assert all(hashlib.sha256((base/name).read_bytes()).hexdigest() == digest for name, digest in frozen["dataset"].items())
    raw_tasks = (base / "tasks.json").read_bytes()
    assert hashlib.sha256(raw_tasks).hexdigest() == frozen["tasks_sha256"]
    tasks = json.loads(raw_tasks)["tasks"]
    baseline_backend = BasicMemoryCLI(base / "vault", base / "runtime/bm-baseline")
    transport = StdioServerParameters(command=sys.executable, args=["-I", str(ROOT / "scripts/kce-mcp.py"), "--config", str(base / "deployment.yaml")], env=ENV)
    rows, contexts, summaries = [], {"bm_full_read": [], "kce_quick": []}, []
    authority = PublicationAuthority(base / "vault", DOMAIN)
    grants = {row["id"]: authority.lookup(row["id"]) for row in frozen["approvals"].values()}
    assert len(grants) == 33 and all(grants.values())
    startup = {}
    async with AsyncExitStack() as stack:
        start = time.perf_counter()
        backend = await stack.enter_async_context(baseline_backend.connect())
        startup["baseline_connect_ms"] = (time.perf_counter()-start)*1000
        start = time.perf_counter()
        await backend.ready()
        startup["baseline_readiness_ms"] = (time.perf_counter()-start)*1000
        startup["baseline_readiness_calls"] = 1
        start = time.perf_counter()
        gateway = await stack.enter_async_context(Client(transport, mode="legacy", read_timeout_seconds=180))
        startup["gateway_connect_including_readiness_ms"] = (time.perf_counter()-start)*1000
        startup["gateway_readiness_calls"] = 1
        for round_number in range(1, 4):
            batch = []
            for index, task in enumerate(tasks):
                result = dict(round=round_number, label=task["label"], heat_group=task["heat_group"], task_class=task["class"])
                order = ["bm_full_read", "kce_quick"] if (index+round_number) % 2 else ["kce_quick", "bm_full_read"]
                result["order"] = order
                for system in order:
                    start = time.perf_counter()
                    if system == "bm_full_read":
                        candidates = await backend.search(task["query"])
                        evidence, used = [], 0
                        for relative in candidates["paths"][:5]:
                            grant = next((g for g in grants.values() if g.relative == relative), None)
                            if grant is None:
                                continue
                            payload = await backend.read(relative)
                            size = len(payload["content"].encode("utf-8"))
                            if used+size > 1500:
                                break
                            used += size
                            evidence.append(dict(id=grant.id, content=payload["content"]))
                    else:
                        response = await gateway.call_tool("kb_search", dict(query=task["query"], top_k=5, budget_bytes=1500))
                        payload = response.structured_content
                        assert isinstance(payload, dict) and payload["ok"], payload
                        evidence = [dict(id=hit["id"], content=hit["content"]) for hit in payload["data"]["hits"]]
                        used = payload["data"]["tokens_estimate"]
                    elapsed = (time.perf_counter()-start)*1000
                    ids = [item["id"] for item in evidence]
                    recall, ndcg = rank_metrics(task["expected"], ids)
                    result[system] = dict(latency_ms=elapsed, ids=ids, content_bytes=used, recall_at_5=recall, ndcg_at_5=ndcg)
                    if round_number == 1:
                        contexts[system].append(dict(label=task["label"], query=task["query"], evidence=evidence))
                rows.append(result)
                batch.append(result)
                with (base / rows_name).open("a", encoding="utf-8") as file:
                    file.write(json.dumps(result)+"\n")
            summary = dict(round=round_number, full_p95_ms=percentile([r["kce_quick"]["latency_ms"] for r in batch], .95),
                hot_p95_ms=percentile([r["kce_quick"]["latency_ms"] for r in batch if r["heat_group"] == "hot"], .95))
            summaries.append(summary)
            print(json.dumps(summary), flush=True)
    unchanged = all(hashlib.sha256((base/name).read_bytes()).hexdigest() == digest for name, digest in frozen["dataset"].items())
    code_unchanged = all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest for name, digest in code_before.items())
    control_unchanged = all(hashlib.sha256((base/name).read_bytes()).hexdigest() == digest for name, digest in control_before.items())
    assert capability_snapshot(base / "capabilities") == frozen["capability_snapshot"]
    save(base / report_name, dict(task="KCE-014", fixture=str(base), phase=phase, rows=rows, summaries=summaries, contexts=contexts,
        startup=startup, startup_scope="真实进程连接/只读就绪单列，首条业务请求仍纳入三轮；非总端到端或模型延迟收益",
        control_sha256=control_before, control_unchanged=control_unchanged, capability_snapshot=frozen["capability_snapshot"],
        tasks_sha256=frozen["tasks_sha256"], original_task_sha256=json.loads(raw_tasks)["original_tasks_sha256"], input_unchanged=unchanged,
        code_sha256=code_before, code_unchanged=code_unchanged,
        note_count=1000, actual_approved_count=33, capabilities=100, scope="追加真实批准回调/整策略与text+structured完整stdio；非模型生成时延/逐任务Token/真人审批或Windows身份认证"))
    assert unchanged and code_unchanged and control_unchanged
    print(json.dumps(dict(stage="benchmarked", fixture=str(base))), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        asyncio.run(prepare())
    elif len(sys.argv) in {3, 4} and sys.argv[1] == "benchmark":
        asyncio.run(benchmark(sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else "before"))
    else:
        raise SystemExit("prepare 或 benchmark ABS_FIXTURE")
