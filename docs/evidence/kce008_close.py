"""绑定 KCE-008 Wiki 实测与内容输入；不执行 Git 写或自动续跑。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8QSSH4G1FMGSAZT0YG4Q9GP"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def call(name, *arguments):
    result = run(name, ARGS + list(arguments))
    if result["exit_code"]:
        raise RuntimeError("AWR 操作失败；先核对 " + name + ".json 再恢复")
    return json.loads(result["stdout"])


def revision():
    return call("KCE-008-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-008-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，先核对状态；禁止覆盖或盲目重试")
    tests = json.loads((EVIDENCE / "KCE-008-tests.json").read_text(encoding="utf-8"))
    live = json.loads((EVIDENCE / "KCE-008-live.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 95 and "\nOK\n" in tests["stderr"]
    assert live["failed"] == 0 and len(live["checks"]) == 12 and all(c["passed"] for c in live["checks"])
    assert (EVIDENCE / "KCE-008-review.md").is_file()
    prepared = call("KCE-008-final-context", "work", "prepare", "KCE-008", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    path = ROOT / "runtime/kce008-management.json"
    save(path, dict(work="KCE-008", session=SESSION, expected_revision=revision(),
        request_key="KCE-008-final-assessment-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
            single_executor=False, no_deferred_wait=True, plan_valid=True, outcome_known=True,
            independently_schedulable_units=1, note="Wiki内部组件与草稿证据链已实测；主agent实施及实测、独立只读评审，无真实资料或生产部署。")))
    call("KCE-008-management", "work", "manage", "--input", str(path), "--json")
    call("KCE-008-final-progress", "work", "progress", "KCE-008", "--session", SESSION,
         "--reason", "95项CI、实际BM CLI/MCP 12项已亲自核对，独立评审及空行限定复核无发现。",
         "--next-action", "绑定完成证据并结束会话；后续KCE-009 Router、heat、fallback与检索Eval。",
         "--expected-revision", str(revision()), "--json")
    current = call("KCE-008-checkpoint-context", "work", "prepare", "KCE-008", "--session", SESSION, "--json")
    call("KCE-008-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-008",
         "--agent", "codex-kce-wiki", "--context-hash", current["context"]["work_context"]["context_hash"],
         "--digest", "Wiki章节与来源版本、预算拒绝、草稿生成及写后失效已实测；ADR-031同步。完整A05/Router/模型质量/真实资料仍未验。",
         "--next-action", "完成内容绑定并登记KCE-009；不自动续跑，不提交。",
         "--expected-revision", str(revision()), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "CODEX-START.md", "pyproject.toml", "ci/check.py",
             "scripts/kce-reviewer.py", "docs/superpowers/plans/2026-12-01-kce008-wiki.md",
             "docs/evidence/KCE-008.md", "docs/evidence/KCE-008-review.md", "docs/evidence/g0_run.py",
             "docs/evidence/g0_linux_chain.py", "docs/evidence/G0-requirements.lock", "docs/evidence/G0-linux-requirements.lock",
             "docs/evidence/sources/basic-memory-1.0.0-ignore_utils.py.txt")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce008_*.py"))
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    files += sorted((ROOT / "examples").glob("*.*"))
    entries = []
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(set(files)):
            data = file.read_bytes()
            relative = file.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
            entries.append(dict(path=relative, sha256=hashlib.sha256(data).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-008-input-snapshot.json", dict(kind="content-input-revision-not-git-commit",
         source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-008")
    report = dict(version=1, work_item="KCE-008", source_sha=source_sha,
        command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce008_verify.py; runtime/g0/venv/Scripts/python.exe docs/evidence/kce008_live.py",
        scope=["Wiki内部渐进读取、固定来源草稿的合成组件与实际BM CLI/MCP", "不是完整A05/G1/G2、模型质量/Token、认证Harness或生产接入认证"],
        verified_at=int(time.time() * 1000), checks=[
            dict(name="受控章节与一致性", passed=True, details="95项CI含14项Wiki；覆盖未审/撤回/污染/原文变化、依赖失效、最后复核、章节歧义、缺章节回退、版本与预算。", criteria=[work["acceptance"][0]]),
            dict(name="固定来源草稿与真实接口", passed=True, details="实际BM CLI/MCP 12项，capture/distill落盘仍draft，固定revision/hash，create-only、敏感保留与写后撤回失败关闭；无模型调用或发布。", criteria=[work["acceptance"][1]]),
            dict(name="文档、评审与范围", passed=True, details="ADR-031、Wiki/API/追踪/README及回滚同步；独立只读14项通过和空行静态复核。完整A05/Router/模型质量与真实资料保持未验。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-008-completion.json"
    save(report_path, report)
    output = call("KCE-008-completion-prepared", "work", "prepare-completion", "KCE-008", "--report", str(report_path),
                  "--evidence-key", "KCE-008-WIKI-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce008-evidence.json", ROOT / "runtime/kce008-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-008-evidence-registered", "evidence", "add", "--input", str(evidence_path),
                      "--expected-revision", str(output["project_revision"]), "--json")
    call("KCE-008-completed", "work", "complete", "KCE-008", "--session", SESSION,
         "--reason", "Wiki内部基础具备95项CI、真实BM 12项及只读评审；完整A05、模型及真实资料门禁保留。",
         "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    call("KCE-008-work-final", "work", "show", "KCE-008", "--source-sha", source_sha, "--json")
    final = call("KCE-008-status-final", "status", "--json")
    print(json.dumps(dict(source_sha=source_sha, counts=final["counts"], project_revision=final["project_revision"])))
