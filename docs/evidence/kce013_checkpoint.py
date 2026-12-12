"""绑定部分证据并保留未完成检查点；不complete，不伪造门禁。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8RJR12M9K74X0FQNT634HKF"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")


def call(name, *args):
    assert not (EVIDENCE / (name + ".json")).exists(), "已有回执，禁止盲重跑"
    result = run(name, ARGS + list(args))
    assert result["exit_code"] == 0, result
    return json.loads(result["stdout"])


def main():
    verified = json.loads((EVIDENCE / "KCE-013-delivery-final.json").read_text(encoding="utf-8"))
    assert verified["failed"] == 0 and all(verified["checks"].values())
    for name, digest in verified["source_files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    prepared = call("KCE-013-partial-context", "work", "prepare", "KCE-013", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    management = dict(work="KCE-013", session=SESSION, expected_revision=prepared["project_revision"],
        request_key="KCE-013-partial-management-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True,
            single_executor=False, no_deferred_wait=False, plan_valid=True, outcome_known=False,
            independently_schedulable_units=1,
            note="可授权恢复组件200CI/17专项/12真实BM/11亲核通过；3评审必须修已关闭。合成Git写例外待答、加密/密钥/真实设备灾备未验，完整013/A17未完成。"))
    managed_path = ROOT / "runtime/kce013-management-partial.json"
    save(managed_path, management)
    call("KCE-013-partial-managed", "work", "manage", "--input", str(managed_path), "--json")
    archive = EVIDENCE / "KCE-013-partial-input-source.zip"
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "pyproject.toml", "ci/check.py",
        "scripts/kce-reviewer.py", "scripts/kce-mcp.py", "docs/superpowers/plans/2026-12-01-kce013-recovery.md",
        "docs/superpowers/plans/2026-12-01-kce-continuation.md")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce013_*.py"))
    files += sorted(p for p in EVIDENCE.glob("KCE-013*") if p.is_file() and p.suffix in {".json", ".md"})
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    files += sorted(p for p in (ROOT / "examples").rglob("*") if p.is_file())
    files += sorted((ROOT / "runtime").glob("kce013-*.txt"))
    entries = []
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            name, raw = path.relative_to(ROOT).as_posix(), path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, raw)
            entries.append(dict(path=name, sha256=hashlib.sha256(raw).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-013-partial-input-snapshot.json", dict(kind="content-input-revision-not-git-commit", source_sha=source_sha, files=entries))
    report = dict(work_item="KCE-013", source_sha=source_sha, task_completed=False, acceptance_A17="Not tested in full",
        actual_results=dict(ci=200, recovery_tests=17, real_bm_checks=12, delivery_checks=11, review_must_fix_open=0),
        limitations=["新合成Git初始化/提交/merge未获明确例外授权", "明文暂存，不是加密/独立密钥或真实设备ACL完整灾备"],
        reports=["KCE-013.md", "KCE-013-review.md", "KCE-013-tests-final.json", "KCE-013-live-final.json", "KCE-013-delivery-final.json"])
    report_path = EVIDENCE / "KCE-013-partial-verification.json"
    save(report_path, report)
    draft = dict(work_item_key="KCE-013", external_key="KCE-013-RECOVERY-PARTIAL-20261201", branch_id=None,
        evidence_type="verification_report", summary="部分恢复组件实测；013/A17未完成，不作为completion证据",
        locator=str(report_path), level="locally_verified", sha256=hashlib.sha256(report_path.read_bytes()).hexdigest(),
        source_sha=source_sha, command="ci/check.py (200); test_recovery.py (17); kce013_live.py (12); kce013_verify.py (11); independent readonly review",
        scope=["本地合成明文恢复暂存、隔离收据、SQLite一致备份和真实BM重建", "新Git冲突/加密/密钥/真实设备ACL与完整A17未验；013未完成"], verified_at=int(time.time() * 1000))
    draft_path = ROOT / "runtime/kce013-evidence-partial.json"
    save(draft_path, draft)
    status = call("KCE-013-partial-status", "status", "--json")
    registered = call("KCE-013-partial-evidence-registered", "evidence", "add", "--input", str(draft_path), "--expected-revision", str(status["project_revision"]), "--json")
    checkpoint = call("KCE-013-partial-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-013",
        "--context-hash", prepared["context"]["work_context"]["context_hash"],
        "--digest", "部分组件200CI/17专项/12BM/11亲核通过；3必须修和文档建议已关闭，源归档绑定。Git冲突未获例外授权，明文暂存不能当加密灾备；013/A17未完成。",
        "--next-action", "查询当前session/claim后原生resume；先核用户对runtime/kce013本地合成Git init/commit/clone/merge例外答复，无答复不执行。加密/独立密钥/真实设备ACL保持未验。不得complete013或启动依赖014。",
        "--expected-revision", str(registered["project_revision"]), "--json")
    blocked = call("KCE-013-partial-blocked", "work", "block", "KCE-013", "--session", SESSION,
        "--reason", "可独立恢复组件已亲验；新合成Git写仍受用户禁止Git初始化/提交约束，例外请求未答；完整加密/密钥/真实设备灾备也无证据。",
        "--blocker", "缺新合成Git写测试的明确例外授权；加密/独立密钥/真实设备ACL灾备未验，不能伪造A17完成。",
        "--next-action", "先核例外答复与当前AWR，再原生恢复013；仅获批范围内做新合成Git冲突与hash恢复。完整加密/设备证据保留，不跳014/G1/G2。",
        "--expected-revision", str(checkpoint["project_revision"]), "--json")
    ended = call("KCE-013-partial-session-incomplete", "session", "end", "--session", SESSION, "--work", "KCE-013", "--outcome", "incomplete",
        "--expected-revision", str(blocked["project_revision"]), "--json")
    print(json.dumps(dict(session=SESSION, source_sha=source_sha, files=len(entries), revision=ended["project_revision"], completed=False)))


if __name__ == "__main__":
    main()
