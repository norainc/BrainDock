"""KCE-014 A12 真实模型 Token 对照基准（Codex CLI 0.174：full vs lazy 三轮对照）。"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce012_codex import toml

CODEX = ROOT / "runtime/kce014/harness-pinned-0174-full-20261206/codex.exe"
PY = ROOT / "runtime/g0/venv/Scripts/python.exe"
MANY_TOOLS = ROOT / "docs/evidence/kce014_many_tools.py"
KCE_MCP = ROOT / "scripts/kce-mcp.py"
SOURCE_FIXTURE = ROOT / "runtime/kce014/authority-full-eval-20261205T142339"
ORIGINAL_TASK_SHA256 = "41a8f74d44d8fac9fb1baac284f05a43b05ef6ef9fdedb5d0e0ec404caef6d23"

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string"},
        "ids": {"type": "array", "items": {"type": "string"}},
        "abstain": {"type": "boolean"},
    },
    "required": ["label", "ids", "abstain"],
    "additionalProperties": False,
}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare_workspace(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    consumer = out_dir / "consumer"
    consumer.mkdir(exist_ok=True)
    schema_path = out_dir / "answer-schema.json"
    if not schema_path.exists():
        schema_path.write_text(json.dumps(ANSWER_SCHEMA, indent=2), encoding="utf-8")

    eval_fixture = out_dir / "fixture"
    if not eval_fixture.exists():
        for name in ("vault", "capabilities", "runtime"):
            shutil.copytree(SOURCE_FIXTURE / name, eval_fixture / name)
        for name in ("deployment.yaml", "deployment.harness.json", "tasks.json", "frozen.json"):
            shutil.copy2(SOURCE_FIXTURE / name, eval_fixture / name)
        profile = eval_fixture / "runtime/bm/profile-v1/config.json"
        cfg = json.loads(profile.read_bytes())
        cfg["projects"]["main"]["path"] = str(eval_fixture / "vault")
        cfg["index_changes"] = False
        cfg["ensure_frontmatter_on_sync"] = False
        profile.write_text(json.dumps(cfg), encoding="utf-8")

        # 同步更新 codex 隔离 sidecar 与 capability_policy 身份字段
        harness_cfg = json.loads((eval_fixture / "deployment.harness.json").read_bytes())
        for target in (harness_cfg, harness_cfg.get("capability_policy")):
            if isinstance(target, dict):
                target["harness"] = "codex"
                target["harness_version"] = "0.174.0-alpha.17"
                target["model_provider"] = None
        (eval_fixture / "deployment.harness.json").write_text(json.dumps(harness_cfg, indent=2), encoding="utf-8")

    return consumer, schema_path, eval_fixture / "deployment.yaml", eval_fixture / "tasks.json"


def run_one(task, mode, round_num, consumer, schema_path, kce_cfg):
    mcp_many = {
        "command": str(PY),
        "args": ["-I", str(MANY_TOOLS)],
        "required": True,
        "startup_timeout_sec": 30,
    }
    mcp_kce = {
        "command": str(PY),
        "args": ["-I", str(KCE_MCP), "--config", str(kce_cfg)],
        "required": True,
        "startup_timeout_sec": 60,
    }
    section_hint = "full" if mode == "full" else "quick"
    prompt = (
        f"Task label: {task['label']}. Query: {task['query']!r}. "
        f"Use the kce MCP `kb_search` tool to search for the query; if any relevant note is returned, "
        f"read it with `kb_read(id=..., section={section_hint!r})`. "
        "Note that expired or unanswerable queries may return no matching notes, in which case abstain=true and ids=[]. "
        "Return ONLY valid JSON matching the output schema."
    )
    extra_flags = ["--enable", "code_mode_tool_search"] if mode == "lazy" else []
    cmd = [
        str(CODEX),
        "--no-daemon",
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--json",
        "--cd",
        str(consumer),
        "--disable",
        "apps",
        "--disable",
        "shell_tool",
        "--disable",
        "multi_agent",
        "--disable",
        "multi_agent_v2",
        "--disable",
        "view_image",
        "--disable",
        "image_generation",
        "--disable",
        "goals",
        "--disable",
        "plugins",
        "-c",
        'web_search="disabled"',
        "-c",
        "analytics.enabled=false",
        "-c",
        'otel.exporter="none"',
        "-c",
        f"mcp_servers.many={toml(mcp_many)}",
        "-c",
        f"mcp_servers.kce={toml(mcp_kce)}",
        "--output-schema",
        str(schema_path),
        *extra_flags,
        prompt,
    ]
    t0 = time.perf_counter()
    r = subprocess.run(
        cmd,
        cwd=str(consumer),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    dt = time.perf_counter() - t0
    events = [json.loads(line) for line in r.stdout.splitlines() if line.strip().startswith("{")]
    usages = [e.get("usage") for e in events if e.get("type") == "turn.completed"]
    tools_called = [
        e["item"].get("tool") or e["item"].get("name")
        for e in events
        if e.get("type") == "item.completed" and "tool" in e.get("item", {}).get("type", "")
    ]
    msgs = [
        e["item"].get("text")
        for e in events
        if e.get("type") == "item.completed" and e.get("item", {}).get("type") == "agent_message"
    ]
    errs = [e for e in events if e.get("type") in ("error", "turn.failed")]
    answer = None
    correct = False
    if len(msgs) == 1:
        try:
            answer = json.loads(msgs[0])
            expected = set(task["expected"])
            got = set(answer.get("ids") or [])
            if expected:
                correct = (got == expected) and (answer.get("abstain") is False)
            else:
                correct = (len(got) == 0) and (answer.get("abstain") is True)
        except Exception:
            answer = None
            correct = False

    total_input = sum(u.get("input_tokens", 0) for u in usages if isinstance(u, dict))
    total_output = sum(u.get("output_tokens", 0) for u in usages if isinstance(u, dict))
    return {
        "round": round_num,
        "label": task["label"],
        "mode": mode,
        "rc": r.returncode,
        "elapsed_s": round(dt, 3),
        "input_tokens": total_input,
        "output_tokens": total_output,
        "tool_calls": len(tools_called),
        "tools": tools_called,
        "correct": correct,
        "answer": answer,
        "errors": errs,
        "stderr_tail": r.stderr[-800:] if r.returncode != 0 else "",
    }


def summarize(rows):
    by_mode = {}
    for mode in ("full", "lazy"):
        subset = [r for r in rows if r["mode"] == mode and r["rc"] == 0 and r["input_tokens"] > 0]
        all_mode = [r for r in rows if r["mode"] == mode]
        by_mode[mode] = {
            "total": len(all_mode),
            "succeeded": len(subset),
            "correct": sum(1 for r in subset if r["correct"]),
            "accuracy": round(sum(1 for r in subset if r["correct"]) / max(1, len(all_mode)), 4),
            "median_input_tokens": statistics.median([r["input_tokens"] for r in subset]) if subset else None,
            "median_elapsed_s": round(statistics.median([r["elapsed_s"] for r in subset]), 3) if subset else None,
            "median_tool_calls": statistics.median([r["tool_calls"] for r in subset]) if subset else None,
        }
    full_tok = by_mode["full"]["median_input_tokens"]
    lazy_tok = by_mode["lazy"]["median_input_tokens"]
    reduction_pct = round((full_tok - lazy_tok) / full_tok * 100, 2) if full_tok and lazy_tok is not None else None
    acc_diff_pp = round((by_mode["full"]["accuracy"] - by_mode["lazy"]["accuracy"]) * 100, 2)
    return {
        "by_mode": by_mode,
        "token_reduction_pct": reduction_pct,
        "accuracy_drop_pp": acc_diff_pp,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "runtime/kce014/a12-benchmark-20261218"))
    parser.add_argument("--round", type=int, default=1)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()

    out_dir = Path(args.out)
    consumer, schema_path, kce_cfg, tasks_path = prepare_workspace(out_dir)
    tasks_data = json.loads(tasks_path.read_text(encoding="utf-8"))
    assert tasks_data["original_tasks_sha256"] == ORIGINAL_TASK_SHA256
    tasks = tasks_data["tasks"]

    rows_file = out_dir / f"round-{args.round}-rows.jsonl"
    existing = {}
    if rows_file.exists():
        for line in rows_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                if item.get("rc") == 0 and item.get("input_tokens", 0) > 0:
                    existing[(item["label"], item["mode"])] = item

    jobs = []
    for idx, task in enumerate(tasks):
        order = ("full", "lazy") if (idx + args.round) % 2 == 0 else ("lazy", "full")
        for mode in order:
            if (task["label"], mode) not in existing:
                jobs.append((task, mode))

    rows = list(existing.values())
    if jobs:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_one, task, mode, args.round, consumer, schema_path, kce_cfg): (task, mode) for task, mode in jobs}
            for fut in as_completed(futures):
                row = fut.result()
                rows.append(row)
                with rows_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(json.dumps({k: row[k] for k in ("round", "label", "mode", "rc", "input_tokens", "correct", "elapsed_s")}, ensure_ascii=False), flush=True)
                if row["rc"] != 0:
                    for pending in futures:
                        pending.cancel()
                    break

    summary = summarize(rows)
    (out_dir / f"round-{args.round}-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("SUMMARY:", json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
