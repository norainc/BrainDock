"""外层等待超时后核原容器结果，再完成模型UID检查；不重跑admin或覆盖现场。"""
import json
from pathlib import Path
import subprocess
import sys
from g0_run import ROOT
sys.path.insert(0,str(ROOT/"packages"))
from kce_core.recovery import _root

IMAGE="sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"
base=_root(sys.argv[1]);log=_root(sys.argv[2]);target=_root(ROOT/"docs/evidence"/sys.argv[3])
assert base.is_relative_to(_root(ROOT/"runtime/kce013")) and base.name.startswith("os-")
assert log.is_relative_to(_root(ROOT/"runtime")) and target.parent==_root(ROOT/"docs/evidence") and target.suffix==".json" and not target.exists()
admin=json.loads(log.read_text(encoding="utf-8").strip())
assert admin["stage"]=="admin" and admin["failed"]==0 and len(admin["checks"])==10 and all(admin["checks"].values())
volume="kce013-key-"+base.name
args=["docker","run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
    "--user","10003:10003","--memory","1g","--cpus","1","--pids-limit","64","--tmpfs","/tmp:rw,noexec,nosuid,size=64m",
    "--tmpfs","/state:rw,noexec,nosuid,size=64m,uid=10003,gid=10003,mode=0700"]
for source,dest in ((ROOT/"packages","/app/packages"),(ROOT/"specs","/app/specs"),(ROOT/"migrations","/app/migrations"),
                    (ROOT/"runtime/g0/linux-bm/site","/usr/local/lib/python3.13/site-packages"),(ROOT/"docs/evidence/kce013_uid_driver.py","/driver.py")):
    source=_root(source);assert source.is_relative_to(_root(ROOT))
    args += ["--mount",f"type=bind,src={source},dst={dest},readonly"]
args += ["--mount",f"type=volume,src={volume},dst=/private,readonly",IMAGE,"python","-I","-B","/driver.py","model"]
r=subprocess.run(args,cwd=ROOT,capture_output=True,encoding="utf-8",timeout=60)
assert r.returncode==0,r.stderr[-2000:]
model=json.loads(r.stdout)
assert model["failed"]==0 and len(model["checks"])==11 and all(model["checks"].values())
with target.open("x",encoding="utf-8") as f:json.dump(dict(fixture=str(base),image=IMAGE,key_volume=volume,key_volume_retained=True,
    admin_result=admin,admin_log=str(log),original_outer_wait="timed out after 240 seconds, actual container followed to its own result; admin not rerun",
    model_result=model,model_command=args,model_exit_code=r.returncode,failed=0,
    scope="actual same-host Linux uid10002/10003 permissions, no original source/other domain mounts; independent key volume0700 and key0600; not Windows multi-account ACL or second hardware"),f,ensure_ascii=False,indent=2)
print(json.dumps(dict(failed=0,checks=21,admin_RTO_seconds=admin["elapsed_seconds"])))
