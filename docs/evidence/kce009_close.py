"""KCE-009 组件完成绑定；不将产品 A06/A12 未验伪造为通过。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8RBQGJ7AA8VSXYC977BMVSZ"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def call(name, *args):
    result = run(name, ARGS + list(args))
    if result["exit_code"]:
        raise RuntimeError("AWR 写入未确认；核对 " + name + ".json 后恢复，禁止盲重试")
    return json.loads(result["stdout"])


def revision():
    return call("KCE-009-status-before-write", "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-009-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有内容快照；核对 AWR 后恢复，不得覆盖或盲重跑")
    tests = json.loads((EVIDENCE / "KCE-009-tests.json").read_text(encoding="utf-8"))
    live = json.loads((EVIDENCE / "KCE-009-live.json").read_text(encoding="utf-8"))
    evaluation = json.loads((EVIDENCE / "KCE-009-eval.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 118 and "\nOK\n" in tests["stderr"]
    assert live["failed"] == 0 and len(live["checks"]) == 7
    assert evaluation["synthetic_note_count"] == 1000 and evaluation["task_count"] >= 30 and len(evaluation["rounds"]) == 3
    assert (EVIDENCE / "KCE-009-review.md").is_file() and (EVIDENCE / "KCE-009.md").is_file()
    prepared = call("KCE-009-final-context", "work", "prepare", "KCE-009", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    path = ROOT / "runtime/kce009-management.json"
    save(path, dict(work="KCE-009", session=SESSION, expected_revision=revision(),
        request_key="KCE-009-final-assessment-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
            single_executor=False, no_deferred_wait=True, plan_valid=True, outcome_known=True,
            independently_schedulable_units=1, note="Router/heat内部组件、实际BM检索诊断与合成批准夹具；主agent亲验，独立评审。完整A06/A12/真实部署未验，未接真实资料。")))
    call("KCE-009-management", "work", "manage", "--input", str(path), "--json")
    current = call("KCE-009-checkpoint-context", "work", "prepare", "KCE-009", "--session", SESSION, "--json")
    call("KCE-009-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-009",
        "--agent", "codex-kce-router", "--context-hash", current["context"]["work_context"]["context_hash"],
        "--digest", "Router/heat组件118项CI、真实BM7项及1k/33查询三轮检索诊断；评审修复并复核，ADR-032同步。完整A05/A06/A07/A12及安全部署未验。",
        "--next-action", "绑定完成证据结束本会话，按用户连续授权新建KCE-010会话并核实启动；不提交。",
        "--expected-revision", str(revision()), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "pyproject.toml", "ci/check.py", "scripts/kce-reviewer.py",
        "docs/superpowers/plans/2026-12-01-kce009-router.md", "docs/superpowers/plans/2026-12-01-kce-continuation.md",
        "docs/evidence/KCE-009.md", "docs/evidence/KCE-009-review.md", "docs/evidence/KCE-009-tests.json",
        "docs/evidence/KCE-009-live.json", "docs/evidence/KCE-009-eval.json", "docs/evidence/KCE-009-hardware.json", "docs/evidence/KCE-009-platform.json",
        "docs/evidence/KCE-009-tasks.json", "docs/evidence/KCE-009-grants.json",
        "docs/evidence/KCE-009-search-contract.json", "docs/evidence/g0_run.py", "docs/evidence/g0_linux_chain.py",
        "docs/evidence/g0_bm_container_start.py", "docs/evidence/G0-requirements.lock", "docs/evidence/G0-linux-requirements.lock")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce009_*.py"))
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
    save(EVIDENCE / "KCE-009-input-snapshot.json", dict(kind="content-input-revision-not-git-commit", source_sha=source_sha,
        archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-009")
    report = dict(version=1, work_item="KCE-009", source_sha=source_sha, verified_at=int(time.time() * 1000),
        command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce009_verify.py; kce009_live.py; kce009_eval.py",
        scope=["合成Router/heat内部组件、真实BM搜索及检索诊断", "不是完整A06/A12、真实模型质量/Token或部署安全认证"], checks=[
            dict(name="受控检索与渐进输出", passed=True, details="118项CI含Router12/heat11；真实PublicationAuthority+BM CLI/MCP7项，未审/撤回/依赖/污染/预算与最终复核。", criteria=[work["acceptance"][0]]),
            dict(name="热度、冷探索与降级", passed=True, details="实际事件六热一冷有界候选探索、衰减/去重/失败未知/负反馈、事件降级；无索引或批准不旁路放行。", criteria=[work["acceptance"][1]]),
            dict(name="实际检索Eval、文档与验收边界", passed=True, details="1k合成笔记/33任务/三轮真实BM基准，Recall/nDCG/字节/延迟逐项保存；明确缓存偏差与无模型质量/Token，完整A06/A12未过不宣称通过；独立评审、ADR-032与回滚同步。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-009-completion.json"
    save(report_path, report)
    output = call("KCE-009-completion-prepared", "work", "prepare-completion", "KCE-009", "--report", str(report_path),
        "--evidence-key", "KCE-009-ROUTER-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce009-evidence.json", ROOT / "runtime/kce009-completion.json"
    save(evidence_path, output["evidence"])
    save(completion_path, output["completion"])
    registered = call("KCE-009-evidence-registered", "evidence", "add", "--input", str(evidence_path),
        "--expected-revision", str(output["project_revision"]), "--json")
    result = call("KCE-009-completed", "work", "complete", "KCE-009", "--session", SESSION,
        "--reason", "Router/heat组件与检索诊断已亲验；完整产品质量/效率、安全及真实资料门禁保留。",
        "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    print(json.dumps(dict(source_sha=source_sha, revision=result["project_revision"])))
