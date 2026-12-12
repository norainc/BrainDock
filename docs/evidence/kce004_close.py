"""将已验证的 KCE-004 输入快照和报告登记到本项目 AWR。无 Git 写操作。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8P9EA2RYQWF0WHP2GAHEX7M"
ARGS = ["awr", "--project", str(ROOT)]


def call(name, *arguments):
    record = run(name, ARGS + list(arguments))
    if record["exit_code"]:
        raise RuntimeError(record["stderr"] or record["stdout"])
    return json.loads(record["stdout"])


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def revision():
    return call("KCE-004-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    result = json.loads((EVIDENCE / "KCE-004-tests.json").read_text(encoding="utf-8"))
    assert result["exit_code"] == 0 and "Ran 15 tests" in result["stderr"] and "\nOK\n" in result["stderr"]
    assert '"count": 2' in result["stdout"]
    status = call("KCE-004-status-preflight", "status", "--json")
    assert status["counts"].get("in_progress") == 1
    prepared = call("KCE-004-context-final", "work", "prepare", "KCE-004", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    management = {
        "work": "KCE-004", "session": SESSION, "expected_revision": revision(),
        "request_key": "KCE-004-final-assessment-20261130",
        "contract_fingerprint": prepared["management"]["contract_fingerprint"],
        "observation": {"observed_at": int(time.time() * 1000), "single_outcome": True,
                        "bounded_scope": True, "single_executor": False, "no_deferred_wait": True,
                        "plan_valid": True, "outcome_known": True, "independently_schedulable_units": 1,
                        "note": "本轮离线基础校验已实施；主 agent 执行，独立只读评审。无生产数据、无提交或云端 CI。"}}
    path = ROOT / "runtime/kce004-management.json"
    save(path, management)
    call("KCE-004-management", "work", "manage", "--input", str(path), "--json")
    call("KCE-004-checkpoint", "session", "checkpoint", "--session", SESSION,
         "--work", "KCE-004", "--context-hash", prepared["context"]["work_context"]["context_hash"],
         "--digest", "15 项负向及正向测试通过、示例通过、独立评审已复核；无 Git 提交。",
         "--next-action", "登记精确输入版本与验收证据；下一任务 KCE-005 的受控 BM Adapter。",
         "--expected-revision", str(revision()), "--json")

    files = [ROOT / "pyproject.toml", ROOT / "README.md", ROOT / "examples/deployment.yaml",
             ROOT / "examples/knowledge-note.md", ROOT / "examples/source-note.md",
             *sorted((ROOT / "packages/kce_core").glob("*.py")),
             ROOT / "ci/check.py", ROOT / "tests/test_foundation.py",
             *sorted((ROOT / "specs").glob("*.json")),
             ROOT / "docs/15-API-MCP-SPEC.md", ROOT / "docs/16-DEVELOPMENT-ROADMAP.md",
             ROOT / "docs/19-ADR.md", ROOT / "docs/21-TRACEABILITY.md",
             ROOT / "docs/superpowers/plans/2026-11-30-kce004-foundation.md",
             EVIDENCE / "KCE-004.md", EVIDENCE / "KCE-004-review.md", EVIDENCE / "kce004_verify.py",
             EVIDENCE / "kce004_close.py", EVIDENCE / "G0-requirements.lock"]
    archive = EVIDENCE / "KCE-004-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，禁止覆盖；先核查上次操作结果")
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
    save(EVIDENCE / "KCE-004-input-snapshot.json", dict(kind="content-input-revision-not-git-commit",
         source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-004")
    report = dict(version=1, work_item="KCE-004", source_sha=source_sha,
                  command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce004_verify.py",
                  scope=["离线合成域基础校验", "不代表完整 A01/A10、OS 隔离或产品验收"],
                  verified_at=int(time.time() * 1000), checks=[
                      dict(name="离线检查实际通过", passed=True, details="15 项 unittest、源码语法和现有部署/知识示例通过，见 KCE-004-tests.json。", criteria=[work["acceptance"][0]]),
                      dict(name="评审与边界文档", passed=True, details="KCE-004-review.md、KCE-004.md、ADR-027 及 docs/15/21 一致；无剩余必须修。", criteria=[work["acceptance"][1]])])
    report_path = EVIDENCE / "KCE-004-completion.json"
    save(report_path, report)
    output = call("KCE-004-completion-prepared", "work", "prepare-completion", "KCE-004",
                  "--report", str(report_path), "--evidence-key", "KCE-004-FOUNDATION-20261130",
                  "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce004-evidence.json", ROOT / "runtime/kce004-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-004-evidence-registered", "evidence", "add", "--input", str(evidence_path),
                      "--expected-revision", str(output["project_revision"]), "--json")
    call("KCE-004-completed", "work", "complete", "KCE-004", "--session", SESSION,
         "--reason", "离线基础子项验证及独立评审完成，产品安全验收仍保留。", "--input", str(completion_path),
         "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    final = call("KCE-004-status-final", "status", "--json")
    print(json.dumps(dict(source_sha=source_sha, counts=final["counts"], project_revision=final["project_revision"])))
