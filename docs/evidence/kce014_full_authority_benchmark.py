"""为已完成的1k合成全批准夹具运行三轮KCE-014 Authority基准。"""
import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath, PureWindowsPath
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import capability_snapshot
from kce_core.harness import TOOL_SCHEMAS
from kce_core.publication.authority import PublicationAuthority
from kce_core.observatory.store import EventStore
from kce009_eval import percentile, rank_metrics
from kce014_full_authority_import import checked as checked_input, files as complete_files, relative as relative_input
from g0_run import ENV
from mcp import Client, StdioServerParameters


DOMAIN = "kce014-authority-eval"
ORIGINAL_TASK_SHA256 = "41a8f74d44d8fac9fb1baac284f05a43b05ef6ef9fdedb5d0e0ec404caef6d23"
DEFAULT_PHASE = "full-current-20261203"
CONTROL_NAMES = (
    "deployment.yaml",
    "deployment.harness.json",
    "vault/.knowledge/review-policy.json",
    "vault/.knowledge/publications.json",
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_new(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def fixture_file(base, relative):
    posix = PurePosixPath(relative)
    windows = PureWindowsPath(relative)
    if posix.is_absolute() or windows.is_absolute() or windows.drive or ".." in posix.parts or "\\" in relative:
        raise ValueError("fixture相对路径越界")
    candidate = base
    for part in posix.parts:
        candidate = candidate / part
        if candidate.is_symlink() or candidate.is_junction():
            raise ValueError("fixture文件路径不得包含符号链接")
    target = candidate.resolve(strict=True)
    target.relative_to(base.resolve(strict=True))
    if not target.is_file():
        raise ValueError("fixture输入不是普通文件")
    return target


def safe_phase(value):
    if not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", value):
        raise argparse.ArgumentTypeError("phase只能包含ASCII字母、数字和单连字符")
    return value


def resolve_fixture(value):
    supplied = Path(value).expanduser().absolute()
    allowed_parent = (ROOT / "runtime/kce014").resolve(strict=True)
    fixture = supplied.resolve(strict=True)
    if supplied.is_symlink() or supplied.is_junction() or supplied != fixture or fixture.parent != allowed_parent or not fixture.name.startswith("authority-full-eval-"):
        raise ValueError("fixture必须是runtime/kce014/authority-full-eval-*下的现存非链接目录")
    if not fixture.is_dir():
        raise ValueError("fixture不是目录")
    return fixture


def capability_file_hashes(root):
    root = root.resolve(strict=True)
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError("能力目录不得包含符号链接")
        if path.is_file():
            hashes[path.relative_to(root).as_posix()] = sha256(path)
    return hashes


def source_names():
    names = [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / "packages/kce_core").rglob("*.py"))]
    names += [path.relative_to(ROOT).as_posix() for path in sorted((ROOT / "specs").glob("*.json"))]
    names += [
        "scripts/kce-mcp.py",
        "docs/evidence/kce009_eval.py",
        "docs/evidence/g0_run.py",
        "docs/evidence/kce014_full_authority_import.py",
        "docs/evidence/kce014_full_authority_benchmark.py",
    ]
    return sorted(set(names))


def validate_task_mapping(tasks_doc, frozen, original_tasks):
    mapping = tasks_doc["id_mapping"]
    approvals = frozen["approvals"]
    assert len(mapping) == 1000 and len(set(mapping.values())) == 1000
    assert set(mapping) == set(approvals)
    approved_ids = {record["id"] for record in approvals.values()}
    assert approved_ids == set(mapping.values()) and len(approved_ids) == 1000
    mapped_tasks = tasks_doc["tasks"]
    assert len(original_tasks) == len(mapped_tasks) == 33
    assert tasks_doc["original_tasks_sha256"] == ORIGINAL_TASK_SHA256
    assert len({task["label"] for task in original_tasks}) == 33
    for original, mapped in zip(original_tasks, mapped_tasks):
        assert original["label"] == mapped["label"]
        assert original.keys() == mapped.keys()
        for key in original:
            if key == "expected":
                assert mapped[key] == [mapping[identifier] for identifier in original[key]]
            elif key == "stale_expected":
                assert mapped[key] == mapping[original[key]]
            else:
                assert mapped[key] == original[key]
    return mapping, mapped_tasks


def validate_approvals(authority, frozen, mapping, dataset_paths):
    approvals = frozen["approvals"]
    assert len(approvals) == 1000
    grants = {}
    relative_paths = set()
    for original_id, approval in approvals.items():
        identifier = mapping[original_id]
        assert approval["id"] == identifier and approval["state"] == "active"
        grant = authority.lookup(identifier)
        assert grant is not None
        assert grant.domain_id == DOMAIN and grant.id == identifier
        assert grant.revision == approval["revision"] and grant.sha256 == approval["checksum"]
        assert grant.access_epoch == approval["access_epoch"]
        assert f"vault/{grant.relative}" in dataset_paths
        relative_paths.add(grant.relative)
        grants[identifier] = grant
    assert len(grants) == len(relative_paths) == 1000
    return grants


def assert_expected_empty_quick(task, result):
    if not task["expected"]:
        assert result["ids"] == [], f"KCE quick returned IDs for negative task {task['label']}"


def verify_import(base, frozen_sha, frozen):
    for mapping in (frozen["knowledge_control_sha256"], frozen["dataset"], frozen["capability_sha256"], frozen["deployment_control_sha256"]):
        assert all(relative_input(name) == name for name in mapping)
    for name in ("import-ownership.json", "import-verified.json", "seed-events.json"):
        checked_input(base / name)
    imported = json.loads((base / "import-verified.json").read_bytes())
    ownership = json.loads((base / "import-ownership.json").read_bytes())
    assert imported["actual_approved_count"] == 1000 and imported["policy_unchanged"] and imported["markdown_unchanged"]
    source = checked_input(Path(imported["source_fixture"]))
    assert source.parent == checked_input(ROOT / "runtime/kce014") and source.name.startswith("full-authority-linux-")
    assert ownership["source"] == str(source)
    for name in ("host-verified.json", "ownership.json", "frozen.json"):
        checked_input(source / name)
    original = json.loads((source / "host-verified.json").read_bytes())
    source_owner = json.loads((source / "ownership.json").read_bytes())
    assert original["stopped"] and original["source_unchanged"]
    assert imported["source_frozen_sha256"] == original["frozen_sha256"] == frozen_sha == sha256(source / "frozen.json")
    assert original["cid"] == ownership["cid"] == source_owner["cid"]
    assert len(original["cid"]) == 64 and re.fullmatch(r"[0-9a-f]{64}", original["cid"])
    assert complete_files(base / "vault/.knowledge") == frozen["knowledge_control_sha256"]
    assert all(sha256(checked_input(base / name)) == value for name,value in frozen["deployment_control_sha256"].items())
    assert complete_files(base / "capabilities") == frozen["capability_sha256"]
    assert sha256(base / "seed-events.json") == frozen["seed_events_sha256"]
    seed = json.loads((base / "seed-events.json").read_bytes())
    assert len(seed) == 100 and len({row["event_id"] for row in seed}) == 100
    store = EventStore(base / "runtime", DOMAIN)
    rows = store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")
    by_id = {row["event_id"]: row for row in rows}
    assert len(by_id) == len(rows) and all(by_id.get(row["event_id"]) == row for row in seed)
    return dict(seed_count=100, total_events=len(rows), extra_events=len(rows)-100,
        start_events_sha256=hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        source_frozen_sha256=frozen_sha), seed, store


async def benchmark(base, phase=DEFAULT_PHASE):
    base = resolve_fixture(base)
    phase = safe_phase(phase)
    report_name = f"benchmark-{phase}.json"
    rows_name = f"benchmark-rows-{phase}.jsonl"
    report_path = base / report_name
    rows_path = base / rows_name
    assert not report_path.exists() and not rows_path.exists()

    frozen_path = base / "frozen.json"
    tasks_path = base / "tasks.json"
    if any(p.is_symlink() or p.is_junction() for p in (frozen_path, tasks_path)):
        raise ValueError("frozen/tasks输入不得为符号链接")
    frozen_bytes_before = frozen_path.read_bytes()
    frozen = json.loads(frozen_bytes_before)
    tasks_bytes_before = tasks_path.read_bytes()
    frozen_sha_before = hashlib.sha256(frozen_bytes_before).hexdigest()
    tasks_sha_before = hashlib.sha256(tasks_bytes_before).hexdigest()
    assert tasks_sha_before == frozen["tasks_sha256"]
    event_input, seed_events, event_store = verify_import(base, frozen_sha_before, frozen)
    dataset = frozen["dataset"]
    assert len(dataset) == 1000
    dataset_paths = set(dataset)
    wiki_root = base / "vault/wiki"
    if wiki_root.is_symlink() or wiki_root.is_junction():
        raise ValueError("正式知识目录不得为符号链接")
    formal_files = {"vault/wiki/"+name for name in complete_files(wiki_root)}
    assert all(path.is_file() for path in wiki_root.iterdir())
    assert formal_files == dataset_paths
    dataset_before = {name: sha256(fixture_file(base, name)) for name in sorted(dataset_paths)}
    assert dataset_before == dataset

    tasks_doc = json.loads(tasks_bytes_before)
    original_root = ROOT / "runtime/kce009/eval-20261201T084549"
    original_tasks_path = original_root / "KCE-009-tasks.json"
    original_tasks_bytes = original_tasks_path.read_bytes()
    assert hashlib.sha256(original_tasks_bytes).hexdigest() == ORIGINAL_TASK_SHA256
    original_tasks = json.loads(original_tasks_bytes)["tasks"]
    mapping, tasks = validate_task_mapping(tasks_doc, frozen, original_tasks)
    assert {Path(name).stem for name in dataset_paths} == set(mapping)

    code_names = source_names()
    code_before = {name: sha256(ROOT / name) for name in code_names}
    if any((base / name).is_symlink() or (base / name).is_junction() for name in CONTROL_NAMES):
        raise ValueError("控制文件不得为符号链接")
    control_before = {name: sha256(base / name) for name in CONTROL_NAMES}
    capability_root = base / "capabilities"
    if capability_root.is_symlink() or capability_root.is_junction():
        raise ValueError("能力目录不得为符号链接")
    capability_before = capability_file_hashes(capability_root)
    capability_snapshot_before = capability_snapshot(capability_root)
    assert capability_snapshot_before == frozen["capability_snapshot"]
    assert sum(Path(name).name == "capability.yaml" for name in capability_before) == 100

    authority = PublicationAuthority(base / "vault", DOMAIN)
    # 仅计时前的完整夹具核验复用官方只读作用域；前后控制SHA与全路径仍重核。
    with authority.read_scope() as final_paths:
        grants = validate_approvals(authority, frozen, mapping, dataset_paths)
        final_paths()
    baseline_backend = BasicMemoryCLI(base / "vault", base / "runtime/bm-baseline")
    transport = StdioServerParameters(
        command=sys.executable,
        args=["-I", str(ROOT / "scripts/kce-mcp.py"), "--config", str(base / "deployment.yaml")],
        env=ENV,
    )
    rows, contexts, summaries = [], {"bm_full_read": [], "kce_quick": []}, []
    startup = {}
    negative_baseline_returns = []
    negative_counts = {}
    rows_path.open("x", encoding="utf-8").close()

    async with AsyncExitStack() as stack:
        started = time.perf_counter()
        backend = await stack.enter_async_context(baseline_backend.connect())
        startup["baseline_connect_ms"] = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        await backend.ready()
        startup["baseline_readiness_ms"] = (time.perf_counter() - started) * 1000
        startup["baseline_readiness_calls"] = 1
        started = time.perf_counter()
        gateway = await stack.enter_async_context(Client(transport, mode="legacy", read_timeout_seconds=180))
        startup["gateway_connect_including_readiness_ms"] = (time.perf_counter() - started) * 1000
        startup["gateway_readiness_calls"] = 1

        for round_number in range(1, 4):
            batch = []
            for index, task in enumerate(tasks):
                result = dict(round=round_number, label=task["label"], heat_group=task["heat_group"], task_class=task["class"])
                order = ["bm_full_read", "kce_quick"] if (index + round_number) % 2 else ["kce_quick", "bm_full_read"]
                result["order"] = order
                for system in order:
                    started = time.perf_counter()
                    if system == "bm_full_read":
                        candidates = await backend.search(task["query"])  # BasicMemoryCLI uses the pinned 30-result search.
                        evidence, used_bytes = [], 0
                        for relative in candidates["paths"][:5]:
                            grant = next((item for item in grants.values() if item.relative == relative), None)
                            if grant is None:
                                continue
                            payload = await backend.read(relative)
                            content = payload["content"]
                            size = len(content.encode("utf-8"))
                            if used_bytes + size > 1500:
                                break
                            used_bytes += size
                            evidence.append(dict(id=grant.id, content=content))
                        ids = [item["id"] for item in evidence]
                        measured = dict(content_bytes=used_bytes, budget_bytes=1500, budget_estimate=None,
                            budget_measure="UTF-8 content bytes")
                    else:
                        response = await gateway.call_tool(
                            "kb_search", dict(query=task["query"], top_k=5, budget_bytes=1500)
                        )
                        payload = response.structured_content
                        assert isinstance(payload, dict) and payload["ok"], payload
                        evidence = [dict(id=hit["id"], content=hit["content"]) for hit in payload["data"]["hits"]]
                        ids = [item["id"] for item in evidence]
                        measured = dict(content_bytes=sum(len(item["content"].encode("utf-8")) for item in evidence),
                            budget_bytes=1500, budget_estimate=payload["data"].get("tokens_estimate"),
                            budget_measure="UTF-8 bytes reported separately; KCE estimate is not model tokens")
                    elapsed = (time.perf_counter() - started) * 1000
                    if system == "kce_quick":
                        assert_expected_empty_quick(task, dict(ids=ids))
                    recall, ndcg = rank_metrics(task["expected"], ids)
                    result[system] = dict(latency_ms=elapsed, ids=ids, recall_at_5=recall, ndcg_at_5=ndcg, **measured)
                    if not task["expected"]:
                        category = task["label"].rsplit("-", 1)[0]
                        key = f"{task['class']}:{category}"
                        counts = negative_counts.setdefault(key, dict(tasks=0, baseline_returned=0, quick_returned=0))
                        if system == "kce_quick":
                            counts["tasks"] += 1
                            counts["quick_returned"] += int(bool(ids))
                        else:
                            counts["baseline_returned"] += int(bool(ids))
                        if system == "bm_full_read" and ids:
                            negative_baseline_returns.append(dict(round=round_number, label=task["label"], ids=ids))
                    if round_number == 1:
                        contexts[system].append(dict(label=task["label"], query=task["query"], evidence=evidence))
                rows.append(result)
                batch.append(result)
                with rows_path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(result, ensure_ascii=False) + "\n")
            summaries.append(dict(
                round=round_number,
                full_p95_ms=percentile([row["kce_quick"]["latency_ms"] for row in batch], .95),
                hot_p95_ms=percentile([row["kce_quick"]["latency_ms"] for row in batch if row["heat_group"] == "hot"], .95),
            ))
            print(json.dumps(summaries[-1]), flush=True)

    dataset_after = {"vault/wiki/"+name: value for name,value in complete_files(wiki_root).items()}
    assert all(path.is_file() for path in wiki_root.iterdir())
    assert complete_files(base / "vault/.knowledge") == frozen["knowledge_control_sha256"]
    final_events = event_store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")
    final_by_id = {row["event_id"]: row for row in final_events}
    assert all(final_by_id.get(row["event_id"]) == row for row in seed_events)
    code_after = {name: sha256(ROOT / name) for name in code_names}
    control_after = {name: sha256(base / name) for name in CONTROL_NAMES}
    capability_after = capability_file_hashes(capability_root)
    capability_snapshot_after = capability_snapshot(capability_root)
    inputs_unchanged = (
        dataset_after == dataset_before == dataset
        and tasks_path.read_bytes() == tasks_bytes_before
        and frozen_path.read_bytes() == frozen_bytes_before
        and code_after == code_before
        and control_after == control_before
        and capability_after == capability_before
        and capability_snapshot_after == capability_snapshot_before
    )
    code_unchanged = code_after == code_before
    control_unchanged = control_after == control_before
    capability_unchanged = capability_after == capability_before and capability_snapshot_after == capability_snapshot_before
    performance_pass = all(row["full_p95_ms"] <= 1500 and row["hot_p95_ms"] <= 500 for row in summaries)
    ranking_not_lower = all(row["kce_quick"][key] >= row["bm_full_read"][key]
        for row in rows for key in ("recall_at_5", "ndcg_at_5") if row["bm_full_read"][key] is not None)
    expired_returns = sum(item["label"].startswith("expired-") for item in negative_baseline_returns)
    no_answer_returns = sum(item["label"].startswith("no-answer-") for item in negative_baseline_returns)
    assert len(rows) == 99 and len(negative_baseline_returns) == expired_returns + no_answer_returns

    report = dict(
        verified_at=datetime.now(timezone.utc).isoformat(), task="KCE-014", fixture=str(base), phase=phase,
        rows=rows, summaries=summaries, contexts=contexts, startup=startup,
        event_input=event_input, events_after=len(final_events), seed_unchanged=True,
        startup_scope="真实进程连接与只读就绪单列；首条业务请求仍计入三轮；不代表总端到端或模型延迟收益",
        original_task_sha256=ORIGINAL_TASK_SHA256,
        frozen_sha256_before=frozen_sha_before, frozen_sha256_after=sha256(frozen_path),
        tasks_sha256_before=tasks_sha_before, tasks_sha256_after=sha256(tasks_path),
        approvals=1000, grants_valid=1000,
        note_count=1000, actual_approved_count=1000,
        capabilities=100, capability_files=len(capability_before), capability_files_sha256=capability_before,
        ranking_not_lower=ranking_not_lower,
        capability_snapshot_before=capability_snapshot_before, capability_snapshot_after=capability_snapshot_after,
        dataset_sha256_before=dataset_before, dataset_sha256_after=dataset_after,
        control_sha256_before=control_before, control_sha256_after=control_after,
        control_unchanged=control_unchanged, capability_unchanged=capability_unchanged,
        code_sha256_before=code_before, code_sha256_after=code_after, code_unchanged=code_unchanged,
        input_unchanged=inputs_unchanged,
        negative_baseline=dict(
            returned_count=len(negative_baseline_returns), quick_returned_count=sum(v["quick_returned"] for v in negative_counts.values()),
            expired_returned_count=expired_returns, no_answer_returned_count=no_answer_returns,
            counts_by_class_and_label=negative_counts, returned=negative_baseline_returns,
            interpretation=f"BM baseline returned {expired_returns} expired and {no_answer_returns} no-answer negative rows; KCE quick returned none. Baseline false positives are recorded, not treated as KCE failures or as a fully passing baseline.",
        ),
        thresholds=dict(hot_p95_ms=500, full_p95_ms=1500),
        gates=dict(
            A06="Fail" if not performance_pass or not ranking_not_lower else "Not tested",
            A06_performance_subcheck="Pass" if performance_pass else "Fail",
            quality="Not tested", model_visible_tokens="Not tested", A12="Not tested",
            interpretation="内容字节与KCE估算值均不是模型真实Token；此runner不调用模型、不证明Token节省或完整质量门槛。",
        ),
        scope="1000篇经PublicationAuthority正式批准的合成笔记；33个原任务映射只改变ID；三轮交错BM/KCE真实stdio基准；非真人审批、生产身份、真实模型Token或完整G2验收",
    )
    save_new(report_path, report)
    assert inputs_unchanged and code_unchanged and control_unchanged and capability_unchanged
    print(json.dumps(dict(stage="benchmarked", report=str(report_path), phase=phase,
        approved=1000, tasks=len(tasks), rounds=3, A06=report["gates"]["A06"]), ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="对已冻结的1k合成全批准夹具运行三轮基准")
    parser.add_argument("fixture", help="runtime/kce014/authority-full-eval-* 现存目录绝对路径")
    parser.add_argument("--phase", type=safe_phase, default=DEFAULT_PHASE)
    args = parser.parse_args()
    asyncio.run(benchmark(args.fixture, args.phase))


if __name__ == "__main__":
    main()
