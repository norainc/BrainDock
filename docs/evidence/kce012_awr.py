"""独立 AWR 合成来源的真实中断/恢复；不注册 Hub，不影响主项目业务项。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[2]


async def main():
    output = ROOT / "docs/evidence" / (sys.argv[sys.argv.index("--output") + 1] if "--output" in sys.argv else "KCE-012-awr.json")
    assert output.parent == ROOT / "docs/evidence"
    assert not output.exists()
    main_ledger = ROOT / ".awr/intake/work-ledger.yaml"
    before = hashlib.sha256(main_ledger.read_bytes()).hexdigest()
    accepting = "--accept-reviewed-preview" in sys.argv
    base = Path(sys.argv[2]).resolve() if accepting else ROOT / "runtime/kce012" / datetime.now(timezone.utc).strftime("awr-%Y%m%dT%H%M%S")
    assert base.is_relative_to(ROOT / "runtime/kce012")
    if not accepting:
        base.mkdir(parents=True)
        (base / "README.md").write_text("# KCE012 AWR synthetic interoperability fixture\nOnly synthetic work sources; no business state.\n", encoding="utf-8")
    manifest = '[project]\nname="kce012-awr-synthetic"\nauthority_mode="source_first"\ncontext_profile="minimal"\nauthorized_roots=[]\n[[sources]]\ndomain="ledger"\nrole="primary"\npath="ledger.yaml"\nadapter="yaml-ledger-v1"\n'
    if not accepting:
        (base / "manifest.toml").write_text(manifest, encoding="utf-8")
    ledger = dict(goals=[dict(id="synthetic-goal", title="Synthetic handoff", status="active", success_criteria=["Recover only from AWR source and checkpoint"])],
        work_items=[dict(id="SYNTHETIC-001", title="Synthetic interoperability", status="planned", goal="synthetic-goal",
            acceptance=["Recover checkpoint without copying task state to KCE"], depends_on=[], next_action="Read synthetic approved knowledge", priority="P0")])
    if not accepting:
        (base / "ledger.yaml").write_text(json.dumps(ledger), encoding="utf-8")
    executable = shutil.which("awr")
    assert executable
    commands = []
    def call(*args, must_pass=True):
        result = subprocess.run([executable, "--project", str(base), *args, "--json"], cwd=base,
            capture_output=True, encoding="utf-8", timeout=30)
        commands.append(dict(args=list(args), exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr))
        if must_pass:
            assert result.returncode == 0, commands[-1]
        return json.loads(result.stdout)
    preview = call("init", "--manifest", str(base / "manifest.toml"))
    # 先保留预览供主 agent 核查，再由显式第二次执行接受；不自动修改主项目映射。
    fingerprint = preview["preview"]["fingerprint"]
    print(json.dumps(dict(preview_keys=list(preview), fingerprint=fingerprint)), flush=True)
    if not accepting:
        with (base / "preview.json").open("x", encoding="utf-8") as file:
            json.dump(dict(preview=preview, commands=commands), file, ensure_ascii=False, indent=2)
        print(str(base), flush=True)
        return
    reviewed = json.loads((base / "preview.json").read_text(encoding="utf-8"))
    assert fingerprint == reviewed["preview"]["preview"]["fingerprint"], "预览变更须重新核查"
    init = call("init", "--manifest", str(base / "manifest.toml"), "--accept", "--expected-preview", fingerprint)
    status = call("status")
    first = call("session", "start", "--work", "SYNTHETIC-001", "--agent", "synthetic-producer", "--provider", "test",
        "--model", "no-model", "--claim", "--expected-revision", str(status["project_revision"]))
    sid = first["session"]["id"]
    prepared = call("work", "prepare", "SYNTHETIC-001", "--session", sid)
    checkpoint = call("session", "checkpoint", "--session", sid, "--work", "SYNTHETIC-001",
        "--context-hash", prepared["context"]["work_context"]["context_hash"], "--digest", "SYNTHETIC_AWR_CHECKPOINT_PROOF: approved knowledge read needed",
        "--next-action", "Resume source and read controlled KCE knowledge", "--expected-revision", str(prepared["project_revision"]))
    ended = call("session", "end", "--session", sid, "--outcome", "interrupted", "--expected-revision", str(checkpoint["project_revision"]))
    resumed = call("session", "resume", "--from-session", sid, "--agent", "synthetic-consumer", "--provider", "test", "--model", "no-model",
        "--claim", "--expected-revision", str(ended["project_revision"]))
    successor = resumed["resumed"]["session"]["id"]
    shown = call("session", "show", successor)
    checks = dict(native_checkpoint_resumed="SYNTHETIC_AWR_CHECKPOINT_PROOF" in json.dumps(resumed),
        new_owned_session=successor != sid and any(c["status"] == "active" and c["session_id"] == successor for c in shown["claims"]))
    call("session", "end", "--session", successor, "--outcome", "ended", "--expected-revision", str(shown["project_revision"]))
    # 真正让后继 KCE 子进程找不到 AWR；它仍可通过固定 BM 检索。
    live_name = sys.argv[sys.argv.index("--live") + 1] if "--live" in sys.argv else "KCE-012-live.json"
    live = json.loads((ROOT / "docs/evidence" / live_name).read_text(encoding="utf-8"))
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"}}
    env.update(PATH=str(base / "no-awr"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    unavailable = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "awr --version"], cwd=base, env=env,
        capture_output=True, encoding="utf-8", errors="replace", timeout=10)
    checks["awr_unavailable"] = unavailable.returncode != 0
    async with Client(StdioServerParameters(**live["transport"], env=env), mode="legacy", read_timeout_seconds=120) as client:
        response = await client.call_tool("kb_search", dict(query="harnessprobe"))
        data = response.structured_content
        if not isinstance(data, dict):
            data = json.loads("".join(b.text for b in response.content if b.type == "text"))
        checks["independent_search_without_awr"] = not response.is_error and data["ok"] and bool(data["data"]["hits"]) and data["work_ref"] is None
        checks["no_work_content_in_response"] = "SYNTHETIC_AWR_CHECKPOINT_PROOF" not in str(data)
    runtime = Path(live["fixture"]) / "runtime"
    checks["no_kce_awr_copy"] = not any(p.name in {"ledger.yaml", "work-ledger.yaml", ".awr", "state.db"} for p in runtime.rglob("*"))
    checks["main_ledger_unchanged"] = hashlib.sha256(main_ledger.read_bytes()).hexdigest() == before
    report = dict(fixture=str(base), commands=commands, checks=checks, failed=sum(not v for v in checks.values()),
        unavailable=dict(exit_code=unavailable.returncode, stderr=unavailable.stderr), response=data,
        scope="Actual AWR0.7.0 source-first CLI producer/consumer sessions without models; not Claude/Codex model handoff or full A14")
    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(checks))
    assert report["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
