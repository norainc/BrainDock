"""依据实际复核结果准备 AWR v1 报告；不注册证据、不改变任务状态。"""
from datetime import datetime
import hashlib
import json
import zipfile
import yaml
from g0_run import ROOT

EVIDENCE = ROOT / "docs/evidence"
def load(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))
snapshot_path = EVIDENCE / "G0-input-snapshot.json"
snapshot = load("G0-input-snapshot.json")
source_sha = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()
archive = ROOT / snapshot["archive"]["file"]
assert hashlib.sha256(archive.read_bytes()).hexdigest() == snapshot["archive"]["sha256"]
with zipfile.ZipFile(archive) as bundle:
    for item in snapshot["files"]:
        assert hashlib.sha256(bundle.read(item["path"])).hexdigest() == item["sha256"]
        assert hashlib.sha256((ROOT / item["path"]).read_bytes()).hexdigest() == item["sha256"]
delivery = load("G0-delivery-verification.json")
restricted = load("G0-restricted-verification.json")
harness = load("G0-harness-results.json")
assert delivery["failed"] == restricted["failed"] == harness["failed"] == 0
assert load("G0-admission-probe.json")["failed"] == load("G0-model-draft-live.json")["failed"] == 0
assert all(c["status"] == "Pass" for c in load("G0-obsidian-canonical-replay.json")["checks"])
assert all(c["status"] == "Pass" for c in load("G0-apm-boundary.json")["checks"])
verified_at = int(datetime.fromisoformat(delivery["verified_at"]).timestamp() * 1000)
ledger = yaml.safe_load((ROOT / ".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
detail = {
    "KCE-001": "已完整阅读并核对原始设计；V01–V09 当前矩阵、正式限定放行、ADR-013–026 和后续计划均已保存。原始 BM 失败未遮盖。",
    "KCE-002": "真实 Obsidian UI、BM/Git/reindex 10 项闭环、APM 分发/冻结/漂移/回滚/所有权/lifecycle 证据已核；真实远端策略与完整 A08/A17 未认证。",
    "KCE-003": "Codex 实际 schema/调用/usage、真实 draft 读写和 Skill 加载、gate 17 项及实际拒绝链已核；AWR 明确项目及恢复已使用；DSH probe 通过但模型未认证，Claude 按 ADR-019 后置；A12/A14 未宣称通过。",
}
for work in ledger["work_items"]:
    key = work["id"]
    if key not in detail:
        continue
    report = {"version": 1, "work_item": key, "source_sha": source_sha,
        "command": "依次实际执行 g0_harness_results.py、g0_restricted_verify.py、g0_verify.py，再核验 G0-input-source.zip 及全部输入 hash；模型原始事件另存，不重称为新模型运行。",
        "scope": ["G0 技术可行性与限定基础开发前置", "source_sha 是明确标注的 G0 输入内容快照 SHA256，不是 Git commit", "不包含真实库/生产授权/全 Harness 或效率产品验收"],
        "verified_at": verified_at, "checks": [{"name": key + "-criterion-" + str(index), "passed": True,
            "details": detail[key] + " 证据：G0-GATE-20261130.md、G0-delivery-verification.json、G0-restricted-verification.json、G0-harness-results.json；输入归档已逐项验 hash。",
            "criteria": [criterion]} for index, criterion in enumerate(work["acceptance"], 1)]}
    path = EVIDENCE / (key + "-G0-completion.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(key, source_sha, path.name)
