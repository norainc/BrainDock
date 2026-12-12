"""亲核本轮原始回执与限定结论；不完成AWR或把未验门禁标Pass。"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import argparse
import json
from pathlib import Path
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce014_model_quality import score
from kce009_eval import percentile, rank_metrics


def read(path):
    return json.loads((ROOT / path).read_bytes())


def phase_name(value):
    if not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", value):
        raise argparse.ArgumentTypeError("phase must contain only ASCII letters, digits, and single hyphen separators")
    return value


def p95(values):
    return percentile(values, .95)


def not_lower(actual, baseline):
    return actual == baseline if actual is None or baseline is None else actual >= baseline


def assert_empty_negative_ids(expected, result):
    if not expected:
        assert not result["ids"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ci-phase", required=True, type=phase_name)
    parser.add_argument("--benchmark-phase", required=True, type=phase_name)
    parser.add_argument("--tag", type=phase_name)
    args = parser.parse_args()
    tag_suffix = f"-{args.tag}" if args.tag else ""
    destination = ROOT / f"docs/evidence/KCE-014-results-{args.ci_phase}-{args.benchmark_phase}{tag_suffix}-20261202.json"
    assert not destination.exists()
    bindings = {}
    def load(name):
        raw = (ROOT / name).read_bytes()
        bindings[name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)
    frozen = load("docs/evidence/KCE-014-frozen-input-20261202.json")
    for name, digest in frozen["notes"].items():
        assert hashlib.sha256((Path(frozen["fixture"])/name).read_bytes()).hexdigest() == digest
        assert hashlib.sha256((ROOT/"runtime/kce014/native-20261202T060118"/name).read_bytes()).hexdigest() == digest
    ci_path = f"docs/evidence/KCE-014-tests-{args.ci_phase}-20261202.json"
    ci = load(ci_path)
    match = re.search(r"Ran (\d+) tests?", ci["stderr"])
    assert ci["exit_code"] == 0 and ci["input_unchanged"] and match
    ci_test_count = int(match.group(1))
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest for name, digest in ci["source_files"].items())
    retrieval = load("runtime/kce014/eval-native-20261202T061212/report.json")
    assert retrieval["unchanged"] and retrieval["task_count"] == 33 and retrieval["note_count"] == 1000
    assert retrieval["tasks_sha256"] == frozen["tasks_sha256"]
    timings = []
    for round_data in retrieval["rounds"]:
        rows = round_data["tasks"]
        timings.append(dict(round=round_data["round"], full_p95_ms=percentile([row["kce_latency_ms"] for row in rows], .95),
            hot_p95_ms=percentile([row["kce_latency_ms"] for row in rows if row["heat_group"] == "hot"], .95)))
    authority_root = "runtime/kce014/authority-eval-20261202T070644"
    authority_meta_path = f"{authority_root}/benchmark-{args.benchmark_phase}.json"
    authority_rows_path = f"{authority_root}/benchmark-rows-{args.benchmark_phase}.jsonl"
    authority_frozen_path = f"{authority_root}/frozen.json"
    authority = load(authority_meta_path)
    authority_frozen = load(authority_frozen_path)
    authority_rows_raw = (ROOT / authority_rows_path).read_bytes()
    bindings[authority_rows_path] = hashlib.sha256(authority_rows_raw).hexdigest()
    authority_rows = [json.loads(line) for line in authority_rows_raw.splitlines() if line]
    authority_tasks_path = f"{authority_root}/tasks.json"
    authority_tasks_raw = (ROOT / authority_tasks_path).read_bytes()
    bindings[authority_tasks_path] = hashlib.sha256(authority_tasks_raw).hexdigest()
    authority_tasks_doc = json.loads(authority_tasks_raw)
    authority_tasks = authority_tasks_doc["tasks"]
    assert authority["task"] == "KCE-014" and authority["phase"] == args.benchmark_phase
    assert authority["input_unchanged"] and authority["code_unchanged"]
    assert authority["note_count"] == 1000 and authority["actual_approved_count"] == 33
    assert authority["tasks_sha256"] == hashlib.sha256(authority_tasks_raw).hexdigest()
    assert authority["tasks_sha256"] == authority_frozen["tasks_sha256"]
    assert authority["original_task_sha256"] == authority_tasks_doc["original_tasks_sha256"] == frozen["tasks_sha256"]
    assert len(authority_frozen["dataset"]) == 1000
    for name, digest in authority_frozen["dataset"].items():
        assert hashlib.sha256((ROOT / authority_root / name).read_bytes()).hexdigest() == digest
    assert len(authority_frozen["approvals"]) == 33
    assert len([path for path in (ROOT / authority_root / "capabilities").iterdir() if path.is_dir()]) == 100
    assert authority["capabilities"] == 100
    assert len(authority_tasks) == 33 and len(authority_rows) == 99
    task_labels = {task["label"] for task in authority_tasks}
    assert len(task_labels) == 33
    assert authority["rows"] == authority_rows
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest
        for name, digest in authority["code_sha256"].items())
    authority_timings = []
    ranking_checks = []
    negative_baseline_returns = []
    negative_counts = {}
    for round_number in (1, 2, 3):
        round_rows = [row for row in authority_rows if row["round"] == round_number]
        assert len(round_rows) == 33 and {row["label"] for row in round_rows} == task_labels
        full = p95([row["kce_quick"]["latency_ms"] for row in round_rows])
        hot = p95([row["kce_quick"]["latency_ms"] for row in round_rows if row["heat_group"] == "hot"])
        summary = next(item for item in authority["summaries"] if item["round"] == round_number)
        assert abs(full-summary["full_p95_ms"]) < 1e-6 and abs(hot-summary["hot_p95_ms"]) < 1e-6
        authority_timings.append(dict(round=round_number, full_p95_ms=full, hot_p95_ms=hot,
            full_pass=full <= 1500, hot_pass=hot <= 500))
        expected_by_label = {task["label"]: set(task["expected"]) for task in authority_tasks}
        task_by_label = {task["label"]: task for task in authority_tasks}
        for row in round_rows:
            task = task_by_label[row["label"]]
            assert row["heat_group"] == task["heat_group"]
            assert row["task_class"] == task["class"]
            base = row["bm_full_read"]
            quick = row["kce_quick"]
            expected = expected_by_label[row["label"]]
            assert_empty_negative_ids(expected, quick)
            if not expected:
                category = row["label"].rsplit("-", 1)[0]
                key = f"{task['class']}:{category}"
                counts = negative_counts.setdefault(key, dict(rows=0, baseline_returned=0, quick_returned=0))
                counts["rows"] += 1
                counts["baseline_returned"] += int(bool(base["ids"]))
                counts["quick_returned"] += int(bool(quick["ids"]))
                if base["ids"]:
                    negative_baseline_returns.append(dict(round=round_number, label=row["label"], ids=base["ids"]))
            baseline_rank = rank_metrics(expected, base["ids"])
            quick_rank = rank_metrics(expected, quick["ids"])
            assert baseline_rank == (base["recall_at_5"], base["ndcg_at_5"])
            assert quick_rank == (quick["recall_at_5"], quick["ndcg_at_5"])
            base_hits = len(expected.intersection(base["ids"]))
            quick_hits = len(expected.intersection(quick["ids"]))
            assert quick_hits >= base_hits
            assert not_lower(quick["recall_at_5"], base["recall_at_5"])
            assert not_lower(quick["ndcg_at_5"], base["ndcg_at_5"])
            ranking_checks.append(dict(round=round_number, label=row["label"],
                baseline_recall_at_5=base["recall_at_5"], quick_recall_at_5=quick["recall_at_5"],
                baseline_ndcg_at_5=base["ndcg_at_5"], quick_ndcg_at_5=quick["ndcg_at_5"],
                hit_count_non_decreasing=quick_hits >= base_hits,
                ranking_metrics_non_decreasing=not_lower(quick["recall_at_5"], base["recall_at_5"])
                    and not_lower(quick["ndcg_at_5"], base["ndcg_at_5"]),
                baseline_ids=base["ids"], quick_ids=quick["ids"]))
    authority_performance = "Pass" if all(row["full_pass"] and row["hot_pass"] for row in authority_timings) else "Fail"
    authority_a06 = "Fail" if authority_performance == "Fail" else "Not tested"
    expired_baseline_returns = sum(item["label"].startswith("expired-") for item in negative_baseline_returns)
    no_answer_baseline_returns = sum(item["label"].startswith("no-answer-") for item in negative_baseline_returns)
    quality_folder = ROOT / "runtime/kce014/quality-20261202T061657"
    tasks = load((quality_folder / "labels.json").relative_to(ROOT).as_posix())
    contexts = load((quality_folder / "contexts.json").relative_to(ROOT).as_posix())
    protocol = load((quality_folder / "protocol.json").relative_to(ROOT).as_posix())
    quality = []
    valid_answers = None
    for path in sorted(quality_folder.glob("round-*.json")):
        result = load(path.relative_to(ROOT).as_posix())
        assert result["exit_code"] == 0 and not result["actual_tool_calls"]
        messages = [event["item"]["text"] for event in result["events"] if event.get("type") == "item.completed" and event["item"].get("type") == "agent_message"]
        assert len(messages) == 1 and len(result["usage"]) == 1
        answers = json.loads(messages[0])["answers"]
        checks = score(answers, tasks, contexts[result["system"]])
        assert checks == result["checks"] and all(check["passed"] for check in checks)
        assert all(hashlib.sha256((quality_folder/name).read_bytes()).hexdigest() == digest for name, digest in result["input_sha256"].items())
        quality.append(dict(round=result["round"], system=result["system"], correct=result["correct"], tasks=33,
            elapsed_seconds=result["elapsed_seconds"], batch_total_usage_not_context_attribution=result["usage"][0]))
        if result["system"] == "bm_full_read":
            valid_answers = answers
    assert len(quality) == 6 and protocol["rounds"] == 3
    counterexamples = {}
    def reject(name, mutate):
        altered = deepcopy(valid_answers)
        mutate(altered)
        counterexamples[name] = not all(check["passed"] for check in score(altered, tasks, contexts["bm_full_read"]))
    reject("wrong-id", lambda a: a[0].update(ids=["KB-FORGED"]))
    reject("fake-quote", lambda a: a[0].update(quotes=["UNSUPPORTED_QUOTE"]))
    reject("positive-abstention", lambda a: a[0].update(abstain=True))
    negative = next(i for i, task in enumerate(tasks) if not task["expected"])
    conflict = next(i for i, task in enumerate(tasks) if task["label"] == "conflicting-claims")
    reject("negative-no-abstention", lambda a: a[negative].update(abstain=False))
    reject("missing-conflict", lambda a: a[conflict].update(conflict=False))
    reject("missing-polarity", lambda a: a[conflict].update(quotes=["paradoxclaim", "paradoxclaim"]))
    reject("duplicate-label", lambda a: a[1].update(label=a[0]["label"]))
    assert all(counterexamples.values())
    checks = {}
    for name, count in (("live-secured", 19), ("invalidation", 19), ("model-injection", 7), ("observatory-live", 8)):
        result = load(f"docs/evidence/KCE-014-{name}-20261202.json")
        assert result["failed"] == 0 and len(result["checks"]) == count
        checks[name] = dict(count=count, failed=0)
    if (ROOT/"docs/evidence/KCE-014-domains-os-20261202.json").exists():
        os_report = load("docs/evidence/KCE-014-domains-os-20261202.json")
        assert os_report["failed"] == 0
        checks["domains-os"] = dict(count=sum(len(row["result"]["checks"]) for row in os_report["stages"])+sum(len(row["checks"]) for row in os_report["probes"]), failed=0)
    else:
        raise RuntimeError("双域OS仍未完成；不能提前冻结当前阶段汇总")
    for name, count in (("KCE-014-recovery-authority-20261202.json", 4),
                        ("KCE-014-recovery-replay-20261202.json", 15),
                        ("KCE-014-drift-live-20261202.json", 10),
                        ("KCE-014-domains-followup-20261202.json", 8)):
        report = load(f"docs/evidence/{name}")
        assert report.get("failed", 0) == 0 and len(report["checks"]) == count
        assert all(value is True for value in report["checks"].values())
        checks[name.removesuffix("-20261202.json")] = dict(count=count, failed=0)
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), task="KCE-014",
        phases=dict(ci=args.ci_phase, authority_benchmark=args.benchmark_phase), input_bindings=bindings,
        ci_tests=ci_test_count, source_unchanged=True, frozen_task_sha256=frozen["tasks_sha256"], retrieval_rounds=timings,
        authority_benchmark=dict(phase=args.benchmark_phase, tasks_sha256=authority["tasks_sha256"],
            original_task_sha256=authority["original_task_sha256"], source_sha256=bindings[authority_meta_path],
            rows_sha256=bindings[authority_rows_path], note_count=authority["note_count"],
            approved_count=authority["actual_approved_count"], capability_count=authority["capabilities"],
            startup=authority.get("startup", "Not recorded in this historical phase"),
            rounds=authority_timings, ranking_checks=ranking_checks,
            negative_baseline=dict(returned_count=len(negative_baseline_returns),
                quick_returned_count=sum(value["quick_returned"] for value in negative_counts.values()),
                expired_returned_count=expired_baseline_returns, no_answer_returned_count=no_answer_baseline_returns,
                counts_by_class_and_label=negative_counts, returned=negative_baseline_returns,
                interpretation=f"BM baseline returned {expired_baseline_returns} expired and {no_answer_baseline_returns} no-answer negative rows; KCE quick returned none. Baseline false positives are recorded, not treated as KCE failures or as a fully passing baseline."),
            A06_performance_subcheck=authority_performance, A06=authority_a06),
        model_quality_batches=quality, scoring_counterexamples=counterexamples, actual_checks=checks,
        quality_interpretation=dict(batch_shape="每个系统每轮一次CLI请求，共33任务共享上下文；6次真实模型生成，不是198次独立调用",
            configured_model="gpt-6.1-sol", observed_cli_version="0.171.0-alpha.13.2", remote_model_version="not independently exposed",
            system_context="CLI系统上下文未完全冻结；首轮baseline input25307，其后27535，不能做知识/工具Token归因",
            quality_drop_pp=0, scope="固定合成检索证据引用/拒答/矛盾grounding，非一般任务或完整Harness端到端质量"),
        gates=dict(G1="Not passed", G2="Not passed", A06=authority_a06 + "：完整质量/真实Token仍未验",
            A06_performance_subcheck=authority_performance + "：Authority 1k/33批准任务三轮full≤1500ms且hot≤500ms",
            A12="Not tested：非逐任务独立全量/lazy对照，无知识+工具真实Token归因/认证lazy模式；不宣称效率MVP"))
    if args.tag:
        result["tag"] = args.tag
    with destination.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), phases=result["phases"], ci=ci_test_count,
        authority_A06=authority_a06, quality_batches=len(quality), checks=checks)))


if __name__ == "__main__":
    main()
