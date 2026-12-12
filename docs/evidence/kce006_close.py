"""绑定 KCE-006 真实报告与内容输入版本；不执行 Git 写或自动后续任务。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8PE5GJJT5ABTZEGCMNM5ABY"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def call(name, *arguments):
    result = run(name, ARGS + list(arguments))
    if result["exit_code"]:
        raise RuntimeError("AWR 操作失败；先核对 " + name + ".json 再恢复")
    return json.loads(result["stdout"])


def revision():
    return call("KCE-006-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-006-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，先检查旧操作状态，禁止覆盖")
    tests = json.loads((EVIDENCE / "KCE-006-tests.json").read_text(encoding="utf-8"))
    demo = json.loads((EVIDENCE / "KCE-006-demo.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 55 and "\nOK\n" in tests["stderr"]
    assert demo["failed"] == 0 and len(demo["checks"]) == 17 and all(item["passed"] for item in demo["checks"])
    assert (EVIDENCE / "KCE-006-review.md").is_file()
    prepared = call("KCE-006-final-context", "work", "prepare", "KCE-006", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    path = ROOT / "runtime/kce006-management.json"
    save(path, dict(work="KCE-006", session=SESSION, expected_revision=revision(),
        request_key="KCE-006-final-assessment-20261130", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
            single_executor=False, no_deferred_wait=True, plan_valid=True, outcome_known=True,
            independently_schedulable_units=1, note="离线合成域事件基础已实施；主 agent 实测、独立只读评审，无真实数据或生产认证。")))
    call("KCE-006-management", "work", "manage", "--input", str(path), "--json")
    call("KCE-006-final-progress", "work", "progress", "KCE-006", "--session", SESSION,
         "--reason", "55 项测试、17 项持久合成实测和评审已核对，准备绑定证据。",
         "--next-action", "登记本轮证据；下一任务 KCE-007 的受控审批、版本与即时失效。",
         "--expected-revision", str(revision()), "--json")
    current = call("KCE-006-checkpoint-context", "work", "prepare", "KCE-006", "--session", SESSION, "--json")
    call("KCE-006-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-006",
         "--agent", "codex-kce-observatory", "--context-hash", current["context"]["work_context"]["context_hash"],
         "--digest", "事件基础、故障/错域拒绝、报告和显式维护已实测，评审无必须修；未安装、提交或接真实数据。",
         "--next-action", "绑定完成报告并结束会话；后续认领 KCE-007。",
         "--expected-revision", str(revision()), "--json")
    names = ["README.md", "AGENTS.md", "pyproject.toml", "ci/check.py", "docs/07-OBSERVATORY-DESIGN.md",
             "docs/14-DATA-MODEL.md", "docs/15-API-MCP-SPEC.md", "docs/19-ADR.md", "docs/21-TRACEABILITY.md",
             "docs/superpowers/plans/2026-11-30-kce006-observatory.md", "docs/evidence/KCE-006.md",
             "docs/evidence/KCE-006-review.md", "docs/evidence/kce006_verify.py", "docs/evidence/kce006_demo.py",
             "docs/evidence/kce006_close.py", "docs/evidence/g0_run.py", "docs/evidence/G0-requirements.lock",
             "examples/deployment.yaml", "examples/knowledge-note.md", "examples/source-note.md", "examples/events.jsonl"]
    files = [ROOT / name for name in names]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    entries = []
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(files):
            data = file.read_bytes()
            relative = file.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2026, 11, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
            entries.append(dict(path=relative, sha256=hashlib.sha256(data).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-006-input-snapshot.json", dict(kind="content-input-revision-not-git-commit",
         source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-006")
    report = dict(version=1, work_item="KCE-006", source_sha=source_sha,
        command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce006_verify.py; runtime/g0/venv/Scripts/python.exe docs/evidence/kce006_demo.py",
        scope=["单域脱敏事件基础与合成 SQLite/CLI 实测", "不是完整 A07/A10、OS 隔离、DLP 或生产部署认证"],
        verified_at=int(time.time() * 1000), checks=[
            dict(name="事件持久化与拒绝", passed=True, details="55 项 CI 覆盖受控 Schema、域、坏库/版本、幂等冲突、无自由 payload 与错域 collector 拒绝。", criteria=[work["acceptance"][0]]),
            dict(name="实测维护、报告与评审", passed=True, details="17 项持久合成 SQLite/CLI/backup/retention 实测，降级/null/反馈语义及独立评审通过，详见 KCE-006.md。", criteria=[work["acceptance"][1]])])
    report_path = EVIDENCE / "KCE-006-completion.json"
    save(report_path, report)
    output = call("KCE-006-completion-prepared", "work", "prepare-completion", "KCE-006", "--report", str(report_path),
                  "--evidence-key", "KCE-006-OBSERVATORY-20261130", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce006-evidence.json", ROOT / "runtime/kce006-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-006-evidence-registered", "evidence", "add", "--input", str(evidence_path),
                      "--expected-revision", str(output["project_revision"]), "--json")
    call("KCE-006-completed", "work", "complete", "KCE-006", "--session", SESSION,
         "--reason", "事件基础子项已有确定性、真实 SQLite/CLI 和评审证据；完整产品门禁保留。",
         "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    call("KCE-006-work-final", "work", "show", "KCE-006", "--source-sha", source_sha, "--json")
    final = call("KCE-006-status-final", "status", "--json")
    print(json.dumps(dict(source_sha=source_sha, counts=final["counts"], project_revision=final["project_revision"])))
