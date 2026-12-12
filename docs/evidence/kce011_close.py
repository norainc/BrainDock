"""绑定真实内容与组件证据，原生AWR收尾；完整A09/A12门禁保持未验。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8REDJNHYYSG6ZZNNRNG0TE5"
ARGS = ["awr", "--project", str(ROOT)]
counter = 0


def save(path, value):
    if path.exists():
        raise RuntimeError("已有输出，先核对当前AWR状态，不覆盖或盲重跑：" + path.name)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def call(name, *args):
    if (EVIDENCE / (name + ".json")).exists():
        raise RuntimeError("已有调用回执，先核对状态再恢复：" + name)
    result = run(name, ARGS + list(args))
    if result["exit_code"]:
        raise RuntimeError("AWR写入未确认，核对回执，不盲重跑：" + name)
    return json.loads(result["stdout"])


def revision():
    global counter
    counter += 1
    return call("KCE-011-close-status-" + str(counter), "status", "--json")["project_revision"]


if __name__ == "__main__":
    archive = EVIDENCE / "KCE-011-input-source.zip"
    if archive.exists():
        raise RuntimeError("已有内容快照，先核对AWR，不盲重跑")
    tests = json.loads((EVIDENCE / "KCE-011-tests-final.json").read_text(encoding="utf-8"))
    assert tests["exit_code"] == 0 and tests["test_count"] == 169 and tests["input_unchanged"]
    assert "\nOK\n" in tests["stderr"] and "skipped=" not in tests["stderr"]
    for name, digest in tests["input_files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    costs = json.loads((EVIDENCE / "KCE-011-cost-observations.json").read_text(encoding="utf-8"))
    assert costs["A12_status"] == "Not tested" and len(costs["observations"]) == 2
    session = call("KCE-011-owned-session-final", "session", "show", SESSION, "--json")
    assert session["session"]["status"] == "active" and any(item["status"] == "active" and item["session_id"] == SESSION for item in session["claims"])
    prepared = call("KCE-011-close-context", "work", "prepare", "KCE-011", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    management = dict(work="KCE-011", session=SESSION, expected_revision=prepared["project_revision"],
        request_key="KCE-011-final-management-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time() * 1000), single_outcome=True, bounded_scope=True, single_executor=False,
            no_deferred_wait=True, plan_valid=True, outcome_known=True, independently_schedulable_units=1,
            note="内部建议模式组件169CI、29定向及独立评审亲核；TTL/发现字节/预算选择已修，A12真实效率与认证部署仍未验。"))
    management_path = ROOT / "runtime/kce011-management-final.json"
    save(management_path, management)
    call("KCE-011-final-managed", "work", "manage", "--input", str(management_path), "--json")
    call("KCE-011-final-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-011",
        "--agent", "codex-kce-composer", "--context-hash", prepared["context"]["work_context"]["context_hash"],
        "--digest", "Composer建议组件169CI无skip、独立29定向；三处缺陷红测修复、实时批准/权限/预算/过期漂移/观测复核；A12与完整A09/G2未验。",
        "--next-action", "绑定内容快照收尾释放claim；工作笔记后按实际AWR稳定ID顺序交接下一会话，保持A06性能失败与A12/G2门禁。",
        "--expected-revision", str(revision()), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "pyproject.toml", "ci/check.py", "scripts/kce-reviewer.py",
        "docs/superpowers/plans/2026-12-01-kce011-composer.md", "docs/superpowers/plans/2026-12-01-kce-continuation.md")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce011_*.py"))
    files += sorted(path for path in EVIDENCE.glob("KCE-011*") if path.is_file() and path.suffix != ".zip")
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    files += sorted(path for path in (ROOT / "examples").rglob("*") if path.is_file())
    files += [EVIDENCE / name for name in ("G0-codex-live-full-readonly.json", "G0-codex-live-proxy-readonly.json", "G0-HARNESS-REPORT.md")]
    entries = []
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            data = path.read_bytes()
            name = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
            entries.append(dict(path=name, sha256=hashlib.sha256(data).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-011-input-snapshot.json", dict(kind="content-input-revision-not-git-commit", source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(item for item in ledger["work_items"] if item["id"] == "KCE-011")
    report = dict(version=1, work_item="KCE-011", source_sha=source_sha, verified_at=int(time.time() * 1000),
        command="kce011_verify.py KCE-011-tests-final.json; kce011_costs.py; independent 29 composer tests",
        scope=["本地合成内部recommendation_only Composer组件", "完整A09认证部署及A12真实30+任务Token/质量未验，不放行G1/G2"], checks=[
            dict(name="确定性选择及失败路径", passed=True, details="169完整CI含29Composer；C0触发词、精确依赖闭包/optional、批准权限许可兼容/出口、预算内贪心、TTL/撤权/源漂移与实际正文输出负测通过。", criteria=[work["acceptance"][0]]),
            dict(name="模式与安全降级", passed=True, details="复核G0真实调用及版本证据；无认证native/proxy，不自报feature升级，恒建议模式并明示fallback；无执行或额外模型；事件故障只降观测，后置复核不放权。", criteria=[work["acceptance"][1]]),
            dict(name="A09组件与A12测量路径及限制", passed=True, details="独立评审两项必须修和主agent预算缺陷红测关闭，169CI亲核hash；旧full/proxy真实input44110/89446已复核，A12仍Not tested；30+同模型真实Token/质量路径写入证据及ADR-034，未宣称效率通过。", criteria=[work["acceptance"][2]])])
    report_path = EVIDENCE / "KCE-011-completion.json"
    save(report_path, report)
    completion = call("KCE-011-completion-prepared", "work", "prepare-completion", "KCE-011", "--report", str(report_path),
        "--evidence-key", "KCE-011-COMPOSER-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce011-evidence.json", ROOT / "runtime/kce011-completion.json"
    save(evidence_path, completion["evidence"])
    save(completion_path, completion["completion"])
    registered = call("KCE-011-evidence-registered", "evidence", "add", "--input", str(evidence_path),
        "--expected-revision", str(completion["project_revision"]), "--json")
    result = call("KCE-011-completed", "work", "complete", "KCE-011", "--session", SESSION,
        "--reason", "Composer内部建议组件与失败降级亲验；完整A09认证部署/A12真实效率/G2未验事实保留。",
        "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    print(json.dumps(dict(source_sha=source_sha, revision=result["project_revision"], files=len(entries))))
