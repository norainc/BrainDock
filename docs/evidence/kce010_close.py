"""KCE-010 真实组件证据绑定与原生 AWR 会话收尾；不伪造完整 A08。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8RD47N5F0130BS1WRZD4K7D"
ARGS = ["awr", "--project", str(ROOT)]
counter = 0


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def call(name, *args):
    result = run(name, ARGS + list(args))
    if result["exit_code"]:
        raise RuntimeError("AWR 写入未确认，先核对 " + name + " 回执，不可盲重跑")
    return json.loads(result["stdout"])


def revision():
    global counter
    counter += 1
    return call("KCE-010-close-status-" + str(counter), "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-010-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有快照，先核对AWR后恢复，禁止覆盖或盲重跑")
    tests = json.loads((EVIDENCE / "KCE-010-tests.json").read_text(encoding="utf-8"))
    apm = json.loads((EVIDENCE / "KCE-010-apm.json").read_text(encoding="utf-8"))
    client = json.loads((EVIDENCE / "KCE-010-client.json").read_text(encoding="utf-8"))
    os_checks = json.loads((EVIDENCE / "KCE-010-os-final-2.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 140 and "\nOK\n" in tests["stderr"] and "skipped=" not in tests["stderr"]
    for name, digest in tests["input_files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    assert apm["failed"] == 0 and len(apm["checks"]) == 16
    assert client["failed"] == 0 and len(client["cases"]) == 2
    assert os_checks["exit_code"] == 0 and os_checks["failed"] == 0 and os_checks["tests"] == 22 and len(os_checks["checks"]) == 10
    assert len(tests["post_review_native_audit"]["verified_files"]) == 20
    assert (EVIDENCE / "KCE-010.md").is_file() and (EVIDENCE / "KCE-010-review.md").is_file()
    prepared = call("KCE-010-close-context", "work", "prepare", "KCE-010", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    call("KCE-010-final-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-010",
        "--agent", "codex-kce-capabilities", "--context-hash", prepared["context"]["work_context"]["context_hash"],
        "--digest", "能力Registry/APM组件140CI、原生16、Codex2、OS10+Linux22亲验；三项评审必须修已关闭；完整A08/G1及认证部署未过，ADR-033同步。",
        "--next-action", "绑定内容快照完成本组件并结束session释放claim；追加工作记录后按连续授权创建KCE-011新会话，不提交。",
        "--expected-revision", str(revision()), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "pyproject.toml", "ci/check.py", "scripts/kce-reviewer.py",
        "docs/superpowers/plans/2026-12-01-kce010-capabilities.md", "docs/superpowers/plans/2026-12-01-kce-continuation.md")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce010_*.py"))
    files += sorted(path for path in EVIDENCE.glob("KCE-010-*") if path.is_file() and path.suffix != ".zip")
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    files += sorted(path for path in (ROOT / "examples").rglob("*") if path.is_file())
    fixture = Path(apm["fixture"])
    files += sorted(path for path in (fixture / "source").rglob("*") if path.is_file())
    files += [fixture / "v1.native.lock.yaml", fixture / "v2.native.lock.yaml"]
    files += [EVIDENCE / "sources" / name for name in ("apm-pinned-LICENSE", "apm-pinned-LICENSING.md",
        "apm-pinned-docs_src_content_docs_reference_cli_install.md", "apm_cli-0.39.1-py3-none-any.whl-METADATA")]
    entries = []
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            data = path.read_bytes()
            name = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
            entries.append(dict(path=name, sha256=hashlib.sha256(data).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-010-input-snapshot.json", dict(kind="content-input-revision-not-git-commit", source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-010")
    report = dict(version=1, work_item="KCE-010", source_sha=source_sha, verified_at=int(time.time() * 1000),
        command="kce010_verify.py; kce010_apm.py; kce010_client.py; kce010_os.py KCE-010-os-final-2.json",
        scope=["本地合成能力清单/Registry及APM原生分发组件", "完整A08/G1、真实Capability Git发布、Claude模型和认证Harness安全未验"], checks=[
            dict(name="固定来源的能力清单与目录", passed=True, details="140CI含Registry14/APM8；strict schema、来源许可声明/正文资源hash、精确依赖DAG、闭包权限、draft及漂移失败关闭；五样例draft，内容快照非Gitcommit。", criteria=[work["acceptance"][0]]),
            dict(name="原生APM分发、锁定与回滚", passed=True, details="实际已审APM0.39.1合成16项，v4原生锁、双target20文件、重复frozen、漂移拒绝、旧审核源旧原生锁回滚、手工文件与未信任lifecycle保护；三处部署集合及未知分支拒绝已修后复审。", criteria=[work["acceptance"][1]]),
            dict(name="客户端、权限证据及真实验收边界", passed=True, details="真实Codex两项no-tools发现/静态拒绝；非root只读无网络容器10项+Linux22全过；独立评审三项必须修关闭，主agent亲核。Claude按ADR-019后置；完整A08/真实执行隔离/G1未验，docs/ADR-033同步。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-010-completion.json"
    save(report_path, report)
    prepared_completion = call("KCE-010-completion-prepared", "work", "prepare-completion", "KCE-010", "--report", str(report_path),
        "--evidence-key", "KCE-010-CAPABILITIES-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce010-evidence.json", ROOT / "runtime/kce010-completion.json"
    save(evidence_path, prepared_completion["evidence"])
    save(completion_path, prepared_completion["completion"])
    registered = call("KCE-010-evidence-registered", "evidence", "add", "--input", str(evidence_path),
        "--expected-revision", str(prepared_completion["project_revision"]), "--json")
    result = call("KCE-010-completed", "work", "complete", "KCE-010", "--session", SESSION,
        "--reason", "能力Registry/APM合成组件及边界证据已亲验；完整A08/G1、Claude及真实部署门禁保留。",
        "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    print(json.dumps(dict(source_sha=source_sha, revision=result["project_revision"], files=len(entries))))
