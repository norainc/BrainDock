"""绑定本轮实测证据和内容输入版本，仅操作 KCE 项目 AWR。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8PC7AAT0NZGQ7C70M45FHBS"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def call(name, *arguments):
    result = run(name, ARGS + list(arguments))
    if result["exit_code"]:
        raise RuntimeError("AWR 操作失败，核查 " + name + ".json 后再决定恢复")
    return json.loads(result["stdout"])


def revision():
    return call("KCE-005-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    tests = json.loads((EVIDENCE / "KCE-005-tests.json").read_text(encoding="utf-8"))
    live = json.loads((EVIDENCE / "KCE-005-live.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and "Ran 37 tests" in tests["stderr"] and "\nOK\n" in tests["stderr"]
    assert live["failed"] == 0 and len(live["checks"]) == 16 and all(item["passed"] for item in live["checks"])
    assert (EVIDENCE / "KCE-005-review.md").is_file()
    prepared = call("KCE-005-final-context", "work", "prepare", "KCE-005", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    observation = dict(work="KCE-005", session=SESSION, expected_revision=revision(),
        request_key="KCE-005-final-assessment-20261130", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
                         single_executor=False, no_deferred_wait=True, plan_valid=True, outcome_known=True,
                         independently_schedulable_units=1,
                         note="主 agent 完成离线合成域 Adapter，独立只读评审已复核；真实 BM/Git 前置实测，不代表完整产品验收。"))
    path = ROOT / "runtime/kce005-management.json"
    save(path, observation)
    call("KCE-005-management", "work", "manage", "--input", str(path), "--json")
    call("KCE-005-final-progress", "work", "progress", "KCE-005", "--session", SESSION,
         "--reason", "真实接口与确定性测试已核对，准备绑定本轮验收证据。",
         "--next-action", "登记本轮证据；下一任务 KCE-006 脱敏事件基础，真实发布仍留 KCE-007。",
         "--expected-revision", str(revision()), "--json")
    current = call("KCE-005-checkpoint-context", "work", "prepare", "KCE-005", "--session", SESSION, "--json")
    call("KCE-005-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-005",
         "--agent", "codex-kce-bm-adapter", "--context-hash", current["context"]["work_context"]["context_hash"],
         "--digest", "37 项测试和 16 项真实 BM/Git 检查通过，评审缺陷已修；无安装、真实资料或 Git 提交。",
         "--next-action", "完成证据绑定并结束会话；后续认领 KCE-006。",
         "--expected-revision", str(revision()), "--json")

    files = [ROOT / name for name in ["README.md", "AGENTS.md", "pyproject.toml", "ci/check.py",
        "docs/03-KNOWLEDGE-SPEC.md", "docs/15-API-MCP-SPEC.md", "docs/19-ADR.md", "docs/21-TRACEABILITY.md",
        "docs/superpowers/plans/2026-11-30-kce005-bm-adapter.md", "docs/evidence/KCE-005.md",
        "docs/evidence/KCE-005-review.md", "docs/evidence/kce005_live.py", "docs/evidence/kce005_verify.py",
        "docs/evidence/kce005_close.py", "docs/evidence/g0_linux_chain.py", "docs/evidence/g0_run.py",
        "docs/evidence/g0_bm_container_start.py", "docs/evidence/G0-requirements.lock",
        "docs/evidence/G0-linux-requirements.lock", "examples/deployment.yaml", "examples/knowledge-note.md", "examples/source-note.md"]]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py")) + sorted((ROOT / "specs").glob("*.json"))
    archive = EVIDENCE / "KCE-005-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，禁止覆盖；先检查上次 AWR 操作结果")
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
    save(EVIDENCE / "KCE-005-input-snapshot.json", dict(kind="content-input-revision-not-git-commit",
         source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-005")
    report = dict(version=1, work_item="KCE-005", source_sha=source_sha,
        command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce005_verify.py; kce005_live.py then --resume-git",
        scope=["离线合成域 Adapter 和公开 BM/Git 前置实测", "不代表完整 A02/A03、安全域、发布或多 Harness 验收"],
        verified_at=int(time.time() * 1000), checks=[
            dict(name="公开接口实测", passed=True, details="KCE-005-live.json 16项，包含草稿、实际污染拒绝、fresh公开索引、既有本地Git版本及dirty停止。", criteria=[work["acceptance"][0]]),
            dict(name="接入边界与实际内容一致性", passed=True, details="37项确定性测试及真实BM污染前置通过，不编辑BM内部DB；accepted未落盘不成功。", criteria=[work["acceptance"][1]]),
            dict(name="证据、降级与独立评审", passed=True, details="KCE-005.md/review、ADR028和接口文档明确未验范围，评审无剩余必须修。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-005-completion.json"
    save(report_path, report)
    output = call("KCE-005-completion-prepared", "work", "prepare-completion", "KCE-005", "--report", str(report_path),
                  "--evidence-key", "KCE-005-BM-ADAPTER-20261130", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce005-evidence.json", ROOT / "runtime/kce005-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-005-evidence-registered", "evidence", "add", "--input", str(evidence_path),
                      "--expected-revision", str(output["project_revision"]), "--json")
    call("KCE-005-completed", "work", "complete", "KCE-005", "--session", SESSION,
         "--reason", "限定 Adapter 基础子项已有真实接口、负测及评审证据，保留完整产品门禁。", "--input", str(completion_path),
         "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    call("KCE-005-work-final", "work", "show", "KCE-005", "--source-sha", source_sha, "--json")
    final = call("KCE-005-status-final", "status", "--json")
    print(json.dumps(dict(source_sha=source_sha, counts=final["counts"], project_revision=final["project_revision"])))
