"""本轮实际内容/证据绑定并原生AWR收尾；不豁免完整兼容/安全/效率门禁。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile

from g0_run import run

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
SESSION = "01M8RH49HRSTR06GZJDREZYT9F"
ARGS = ["awr", "--project", str(ROOT)]


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")


def call(name, *args):
    assert not (EVIDENCE / (name + ".json")).exists(), "已有回执，先核状态，禁止盲重跑"
    result = run(name, ARGS + list(args))
    assert result["exit_code"] == 0, result
    return json.loads(result["stdout"])


def main():
    archive = EVIDENCE / "KCE-012-input-source.zip"
    assert not archive.exists()
    delivery = json.loads((EVIDENCE / "KCE-012-delivery-verification.json").read_text(encoding="utf-8"))
    assert delivery["failed"] == 0 and all(delivery["checks"].values())
    for name, digest in delivery["source_files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    assert (EVIDENCE / "KCE-012-review.md").is_file()
    owned = call("KCE-012-owned-session-final", "session", "show", SESSION, "--json")
    assert owned["session"]["status"] == "active" and any(c["status"] == "active" and c["session_id"] == SESSION for c in owned["claims"])
    prepared = call("KCE-012-close-context", "work", "prepare", "KCE-012", "--session", SESSION, "--json")
    assert prepared["work"]["status"] == "in_progress"
    # 来源刷新后，再绑定当前契约和已知结果；不借管理分类跳过任何完成条件。
    management = dict(work="KCE-012", session=SESSION, expected_revision=prepared["project_revision"],
        request_key="KCE-012-close-management-20261201", contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time()*1000),single_outcome=True,bounded_scope=True,single_executor=False,
            no_deferred_wait=True,plan_valid=True,outcome_known=True,independently_schedulable_units=1,
            note="183CI、43独立定向、19SDK/9Codex/9DSH/7AWR/6cross、10证据亲核；必须修和建议均关闭，完整A03/A13/A14及安全效率门禁未验保留。"))
    management_path = ROOT / "runtime/kce012-management-close.json"
    save(management_path, management)
    managed = call("KCE-012-close-managed", "work", "manage", "--input", str(management_path), "--json")
    status = call("KCE-012-close-status-1", "status", "--json")
    call("KCE-012-close-checkpoint", "session", "checkpoint", "--session", SESSION, "--work", "KCE-012",
        "--context-hash", prepared["context"]["work_context"]["context_hash"], "--digest",
        "受控六工具合成跨读与AWR边界亲验完成；独立评审无未关闭必须修。不是完整多Harness模型、真人审核或生产隔离认证。",
        "--next-action", "内容绑定完成结束并释放claim；记录笔记后新会话按实际来源顺次KCE-013，保持全部未验和失败门禁。",
        "--expected-revision", str(status["project_revision"]), "--json")
    files = [ROOT / name for name in ("README.md", "AGENTS.md", "pyproject.toml", "ci/check.py", "scripts/kce-reviewer.py", "scripts/kce-mcp.py",
        "docs/superpowers/plans/2026-12-01-kce012-harness.md", "docs/superpowers/plans/2026-12-01-kce-continuation.md")]
    files += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    files += sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")) + sorted(EVIDENCE.glob("kce012_*.py")) + [EVIDENCE / "kce012_dsh.mjs"]
    files += sorted(p for p in EVIDENCE.glob("KCE-012*") if p.is_file() and p.suffix != ".zip")
    files += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    files += sorted(p for p in (ROOT / "examples").rglob("*") if p.is_file())
    entries = []
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            data, name = path.read_bytes(), path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026,12,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
            entries.append(dict(path=name,sha256=hashlib.sha256(data).hexdigest()))
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE / "KCE-012-input-snapshot.json", dict(kind="content-input-revision-not-git-commit", source_sha=source_sha, archive=archive.name, files=entries))
    ledger = json.loads((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work = next(w for w in ledger["work_items"] if w["id"] == "KCE-012")
    report = dict(version=1,work_item="KCE-012",source_sha=source_sha,verified_at=int(time.time()*1000),
        command="ci/check.py (183); kce012_live.py; kce012_codex.py; installed kce012_dsh.mjs; kce012_awr.py; kce012_cross.py; kce012_verify.py; independent 43 tests/review",
        scope=["本地合成受控stdio、可用客户端公开桥接与AWR边界组件", "Claude按ADR019后置，DeepSeek模型/live注册未验，完整A03/A13/A14与生产安全/效率/G1/G2不放行"],checks=[
            dict(name="受控接入与明确后置范围",passed=True,criteria=[work["acceptance"][0]],
                details="183CI及实际19SDK/9Codex/6反向cross；draft-only、精确批准/版本/来源、跨域/白名单/撤权/末尾策略负测；合成受信审核非真人；Claude按ADR019后置，不称完整A03。"),
            dict(name="DeepSeek安装版实际接口与未验降级",passed=True,criteria=[work["acceptance"][1]],
                details="0.2.2-rc.3安装公开probe/bridge+SDK2.2.0，实际跨读Codex受信测试已审稿和反向draft、拒绝/关闭9检查；无live profile/native/PTC/模型认证，未配置独立获准模型路由，明确Not tested。"),
            dict(name="AWR来源连续性与不可用独立检索",passed=True,criteria=[work["acceptance"][2]],
                details="AWR0.7.0独立合成来源原生预览/owned checkpoint/interrupted/resume/end与不可用检索7检查，主业务来源hash不变；KCE无任务副本；Claude模型A14后置未验。43独立定向和最终文档评审无未关闭必须修。")])
    path = EVIDENCE / "KCE-012-completion.json"
    save(path, report)
    prepared_completion = call("KCE-012-completion-prepared", "work", "prepare-completion", "KCE-012", "--report", str(path),
        "--evidence-key", "KCE-012-HARNESS-20261201", "--source-sha", source_sha, "--json")
    evidence_path, completion_path = ROOT / "runtime/kce012-evidence.json", ROOT / "runtime/kce012-completion.json"
    save(evidence_path, prepared_completion["evidence"]); save(completion_path, prepared_completion["completion"])
    registered = call("KCE-012-evidence-registered", "evidence", "add", "--input", str(evidence_path),
        "--expected-revision", str(prepared_completion["project_revision"]), "--json")
    result = call("KCE-012-completed", "work", "complete", "KCE-012", "--session", SESSION,
        "--reason", "受控合成客户端与AWR边界交付亲验；Claude后置及DSH模型/完整A03/A13/A14/OS/A06性能/A12/G2缺口保留，不冒称完整兼容。",
        "--input", str(completion_path), "--expected-revision", str(registered["project_revision"]), "--end-session", "--json")
    print(json.dumps(dict(source_sha=source_sha,revision=result["project_revision"],files=len(entries))))


if __name__ == "__main__":
    main()
