"""KCE-013实际内容绑定、完成owned任务并释放；不豁免完整A17/G2。"""
import hashlib
import json
from pathlib import Path
import time
import zipfile
from g0_run import run

ROOT=Path(__file__).resolve().parents[2]
EVIDENCE=ROOT/"docs/evidence"
SESSION="01M8RW7Z4YSHJHP0JSTGMGNSAM"
ARGS=["awr","--project",str(ROOT)]

def save(path,value):
    with path.open("x",encoding="utf-8") as file:
        json.dump(value,file,ensure_ascii=False,indent=2);file.write("\n")

def call(name,*args):
    assert not (EVIDENCE/(name+".json")).exists(),"已有回执，先核状态，禁止盲重跑"
    result=run(name,ARGS+list(args));assert result["exit_code"]==0,result
    return json.loads(result["stdout"])

def main():
    delivery=json.loads((EVIDENCE/"KCE-013-final-delivery-verified.json").read_text(encoding="utf-8"))
    assert delivery["failed"]==0 and len(delivery["checks"])==20 and all(delivery["checks"].values())
    for name,sha in delivery["source_files"].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha,name
    owned=call("KCE-013-owned-session-final","session","show",SESSION,"--json")
    assert owned["session"]["status"]=="active" and any(c["status"]=="active" and c["session_id"]==SESSION for c in owned["claims"])
    prepared=call("KCE-013-close-context","work","prepare","KCE-013","--session",SESSION,"--json")
    assert prepared["work"]["status"]=="in_progress"
    management=dict(work="KCE-013",session=SESSION,expected_revision=prepared["project_revision"],
        request_key="KCE-013-close-management-20261201",contract_fingerprint=prepared["management"]["contract_fingerprint"],
        observation=dict(observed_at=int(time.time()*1000),single_outcome=True,bounded_scope=True,single_executor=False,
            no_deferred_wait=True,plan_valid=True,outcome_known=True,independently_schedulable_units=1,
            note="本地合成契约：214CI/53独立定向、16原生Git1k/5最终封存/6有效100draft/21实际UID/20亲核；必须修全部关闭。真实第二硬件/WindowsACL/远端供应商/完整A17/G2未认证。"))
    managed_path=ROOT/"runtime/kce013-management-close.json";save(managed_path,management)
    call("KCE-013-close-managed","work","manage","--input",str(managed_path),"--json")
    status=call("KCE-013-close-status-1","status","--json")
    call("KCE-013-close-checkpoint","session","checkpoint","--session",SESSION,"--work","KCE-013",
        "--context-hash",prepared["context"]["work_context"]["context_hash"],"--digest",
        "真实本地双clone冲突、AEAD独立key/实际UID EACCES、1k索引/事件/bare恢复及20终核完成，全部必须修关闭；根非Git无提交。非完整真实设备A17或G2认证。",
        "--next-action","绑定当前内容/证据后结束释放；笔记与归档核对后同项目新会话KCE-014，先冻完整门禁矩阵及修复A06性能，保留Token/质量/Claude后置缺口。",
        "--expected-revision",str(status["project_revision"]),"--json")
    archive=EVIDENCE/"KCE-013-final-input-source.zip";assert not archive.exists()
    files=[ROOT/name for name in ("README.md","AGENTS.md","pyproject.toml","ci/check.py","scripts/kce-reviewer.py","scripts/kce-mcp.py",
        "docs/superpowers/plans/2026-12-01-kce013-recovery.md","docs/superpowers/plans/2026-12-01-kce-continuation.md")]
    files+=sorted((ROOT/"packages/kce_core").rglob("*.py"))+sorted((ROOT/"tests").glob("test_*.py"))
    files+=sorted((ROOT/"docs").glob("[0-9][0-9]-*.md"))+sorted(EVIDENCE.glob("kce013_*.py"))
    files+=sorted(p for p in EVIDENCE.glob("KCE-013*") if p.is_file() and p.suffix in {".json",".md"})
    files+=sorted((ROOT/"specs").glob("*.json"))+sorted((ROOT/"migrations").glob("*.sql"))
    files+=sorted(p for p in (ROOT/"examples").rglob("*") if p.is_file())+sorted((ROOT/"runtime").glob("kce013-*.txt"))
    # 不递归收集runtime，不纳入任何密钥、密钥卷、凭据或恢复原文。
    entries=[]
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            raw,name=path.read_bytes(),path.relative_to(ROOT).as_posix()
            info=zipfile.ZipInfo(name,date_time=(2026,12,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            bundle.writestr(info,raw);entries.append(dict(path=name,sha256=hashlib.sha256(raw).hexdigest()))
    source_sha=hashlib.sha256(archive.read_bytes()).hexdigest()
    save(EVIDENCE/"KCE-013-final-input-snapshot.json",dict(kind="content-input-revision-not-git-commit",source_sha=source_sha,archive=archive.name,files=entries))
    ledger=json.loads((ROOT/".awr/intake/work-ledger.yaml").read_text(encoding="utf-8"))
    work=next(w for w in ledger["work_items"] if w["id"]=="KCE-013")
    report=dict(version=1,work_item="KCE-013",source_sha=source_sha,verified_at=int(time.time()*1000),
        command="ci/check.py 214; independent 53; kce013_disaster native16; seal_final5; valid capability6; OS21; final_verify20",
        scope=["路线图/AWR三条的本地合成Git冲突与标准加密隔离恢复实施", "同物理宿主双clone/实际Linux UID；真实第二硬件/WindowsACL/远端服务/完整A17/G2不放行"],
        checks=[dict(name="真实本地Git冲突保留双方与离线批准边界",passed=True,criteria=[work["acceptance"][0]],
            details="Git2.55本地bare/双clone真实unmerged三stage、双方commit/内容保留；脏工作区不索引不覆盖，外改正文不能沿旧批准读；已有实际BM12离线/撤权负例及当前CI214验证默认读预算未扩大。合成身份单命令-c，不改根项目/真实库/全局配置，无网络remote或push。"),
        dict(name="分域AEAD独立密钥及一致事件隔离恢复",passed=True,criteria=[work["acceptance"][1]],
            details="已审cryptography50.0.2 Windows/Linux各121 RECORD；标准AES256GCM+domain AAD，独立key无明文纳入。1206文件最终封存5核、SQLite backup/integrity/event1、Git bare/fsck/HEAD与双方提交、旧批准audit不安装；原撤权保留。另100Schema有效draft能力同Catalog/权限/内容快照6核。无原始源挂载实际UID10002恢复1k，UID10003读同key卷真实EACCES。"),
        dict(name="先行故障负测与真实版本/hash/身份/RTO-RPO证据",passed=True,criteria=[work["acceptance"][2]],
            details="缺/错钥、错域、篡改、缺失/额外/覆盖/索引不可用、写时key轮换等先负测修复；原生16 RTO142.93s/RPO70.61s且明确丢后续1事件，实际Linux1CPU1GiB RTO428.85s/21核。240外层及索引UNAVAILABLE失败保留；受信索引600和模型读90隔离。20终核固定原manifest/完整payload/密文/bundle与seed撤权；53独立复核无未关必须修。不把同机模拟设备/文件remote/本次计时冒称真实第二硬件、WindowsACL、真实远端供应商或长期完整灾备。")])
    report_path=EVIDENCE/"KCE-013-completion.json";save(report_path,report)
    prepared_completion=call("KCE-013-completion-prepared","work","prepare-completion","KCE-013","--report",str(report_path),
        "--evidence-key","KCE-013-RECOVERY-20261201","--source-sha",source_sha,"--json")
    evidence_path,completion_path=ROOT/"runtime/kce013-evidence-final.json",ROOT/"runtime/kce013-completion-final.json"
    save(evidence_path,prepared_completion["evidence"]);save(completion_path,prepared_completion["completion"])
    registered=call("KCE-013-evidence-registered","evidence","add","--input",str(evidence_path),"--expected-revision",str(prepared_completion["project_revision"]),"--json")
    result=call("KCE-013-completed","work","complete","KCE-013","--session",SESSION,
        "--reason","本地合成Git/标准AEAD独立key/1k恢复/实际UID边界及全部三条任务契约亲验；保留真实硬件/WindowsACL/远端供应商/完整A17/G2缺口，不作完整产品认证。",
        "--input",str(completion_path),"--expected-revision",str(registered["project_revision"]),"--end-session","--json")
    print(json.dumps(dict(source_sha=source_sha,revision=result["project_revision"],files=len(entries),session=SESSION)))

if __name__=="__main__":main()
