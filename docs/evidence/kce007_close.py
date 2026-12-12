"""绑定 KCE-007 实测与内容输入；不执行 Git 写或自动续跑。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8QPG7JQ8F4H66EG6A4ZCGKP"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def call(name, *arguments):
    result = run(name, ARGS + list(arguments))
    if result["exit_code"]:
        raise RuntimeError("AWR 操作失败；先核对 " + name + ".json 再恢复")
    return json.loads(result["stdout"])


def revision():
    return call("KCE-007-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-007-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，先核对状态；禁止覆盖或盲目重试")
    tests = json.loads((EVIDENCE / "KCE-007-tests.json").read_text(encoding="utf-8"))
    live = json.loads((EVIDENCE / "KCE-007-live.json").read_text(encoding="utf-8"))
    boundary = json.loads((EVIDENCE / "KCE-007-os-boundary.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 81 and "\nOK\n" in tests["stderr"]
    assert live["failed"] == 0 and len(live["checks"]) == 12 and all(c["passed"] for c in live["checks"])
    checks = [c for stage in boundary["stages"] for c in stage["checks"]]
    assert boundary["failed"] == 0 and len(checks) == 25 and all(c["passed"] for c in checks)
    assert (EVIDENCE / "KCE-007-review.md").is_file()
    prepared = call("KCE-007-final-context", "work", "prepare", "KCE-007", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    path = ROOT / "runtime/kce007-management.json"
    save(path, dict(work="KCE-007", session=SESSION, expected_revision=revision(),
        request_key="KCE-007-final-assessment-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
            single_executor=False, no_deferred_wait=True, plan_valid=True, outcome_known=True,
            independently_schedulable_units=1, note="受控发布合成组件实测完成；主 agent 实施及实测，独立只读评审，未接真实资料或生产部署。")))
    call("KCE-007-management", "work", "manage", "--input", str(path), "--json")
    call("KCE-007-final-progress", "work", "progress", "KCE-007", "--session", SESSION,
         "--reason", "81 项 CI、Windows BM 12 项、三 UID 25 项已亲自核对，末轮限定复核无新增问题。",
         "--next-action", "绑定完成证据并结束会话；后续 KCE-008 Wiki 渐进读取与草稿证据链。",
         "--expected-revision", str(revision()), "--json")
    current = call("KCE-007-checkpoint-context", "work", "prepare", "KCE-007", "--session", SESSION, "--json")
    call("KCE-007-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-007",
         "--agent", "codex-kce-publication", "--context-hash", current["context"]["work_context"]["context_hash"],
         "--digest", "受控候选、OS 身份、CAS、来源、两阶段发布、即时撤回及失败关闭已实测；文档 ADR-030 同步。未认证完整 Harness/Windows 多用户/真实资料。",
         "--next-action", "完成内容绑定并登记 KCE-008；不自动续跑，不提交。",
         "--expected-revision", str(revision()), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "CODEX-START.md", "pyproject.toml", "ci/check.py",
             "scripts/kce-reviewer.py", "docs/superpowers/plans/2026-12-01-kce007-publication.md",
             "docs/evidence/KCE-007.md", "docs/evidence/KCE-007-review.md", "docs/evidence/g0_run.py",
             "docs/evidence/g0_linux_chain.py", "docs/evidence/G0-requirements.lock", "docs/evidence/G0-linux-requirements.lock",
             "docs/evidence/sources/basic-memory-1.0.0-ignore_utils.py.txt")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce007_*.py"))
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
    save(EVIDENCE / "KCE-007-input-snapshot.json", dict(kind="content-input-revision-not-git-commit",
         source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-007")
    report = dict(version=1, work_item="KCE-007", source_sha=source_sha,
        command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce007_verify.py; runtime/g0/venv/Scripts/python.exe docs/evidence/kce007_live.py; runtime/g0/venv/Scripts/python.exe docs/evidence/kce007_os_probe.py",
        scope=["受控发布、来源与即时失效的合成域组件和真实 BM/OS 夹具", "不是完整 A04/A11、G1/G2、认证 Harness、Windows 多用户或生产接入认证"],
        verified_at=int(time.time() * 1000), checks=[
            dict(name="候选、真实 OS reviewer、版本及来源", passed=True, details="81 项 CI 覆盖身份/参数、冻结候选、CAS、来源收据、显式版本及 unresolved 注册失效；三 UID 夹具独立 reviewer。", criteria=[work["acceptance"][0]]),
            dict(name="输出复核、即时失效及失败关闭", passed=True, details="Windows 实际 BM 12 项，OS 25 项；CI 覆盖暂停读/collector 后撤回、晚到索引、并发锁、竞争原文保留、墓碑及目录失败。", criteria=[work["acceptance"][1]]),
            dict(name="文档、评审及边界", passed=True, details="ADR-030、接口/Schema/安全/运维及证据同步；独立评审缺口修复后主 agent 亲自复跑。真实资料禁用，保留完整执行及灾备门禁。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-007-completion.json"
    save(report_path, report)
    output = call("KCE-007-completion-prepared", "work", "prepare-completion", "KCE-007", "--report", str(report_path),
                  "--evidence-key", "KCE-007-PUBLICATION-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce007-evidence.json", ROOT / "runtime/kce007-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-007-evidence-registered", "evidence", "add", "--input", str(evidence_path),
                      "--expected-revision", str(output["project_revision"]), "--json")
    call("KCE-007-completed", "work", "complete", "KCE-007", "--session", SESSION,
         "--reason", "受控发布基础具备确定性、真实 BM/OS 及只读评审证据；完整产品及真实资料门禁保留。",
         "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    call("KCE-007-work-final", "work", "show", "KCE-007", "--source-sha", source_sha, "--json")
    final = call("KCE-007-status-final", "status", "--json")
    print(json.dumps(dict(source_sha=source_sha, counts=final["counts"], project_revision=final["project_revision"])))
