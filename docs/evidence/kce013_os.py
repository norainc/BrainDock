"""复用固定已审镜像/依赖；源不挂载，密文+独立key恢复到新目录。"""
from datetime import datetime,timezone
import json
from pathlib import Path
import subprocess
import sys
from g0_run import ROOT
sys.path.insert(0,str(ROOT/"packages"))
from kce_core.recovery import _root

IMAGE="sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"
evidence=_root(ROOT/"docs/evidence")
source_path=_root(evidence/sys.argv[1])
assert source_path.parent==evidence and source_path.suffix==".json"
source=json.loads(source_path.read_text(encoding="utf-8"))
fixture=_root(source["fixture"])
assert fixture.is_relative_to(_root(ROOT/"runtime/kce013"))
target=_root(evidence/sys.argv[2])
assert target.parent==evidence and target.suffix==".json" and not target.exists()
base=ROOT/"runtime/kce013"/datetime.now(timezone.utc).strftime("os-%Y%m%dT%H%M%S")
(base/"admin-output").mkdir(parents=True);(base/"model-inbox").mkdir()
volume="kce013-key-"+base.name
created=subprocess.run(["docker","volume","create",volume],capture_output=True,encoding="utf-8",timeout=30)
assert created.returncode==0
prepare=["docker","run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--cap-add","CHOWN",
    "--security-opt","no-new-privileges","--mount",f"type=volume,src={volume},dst=/private",IMAGE,"python","-I","-B","-c",
    "import os;os.chmod('/private',0o700);os.chown('/private',10002,10002)"]
prepared=subprocess.run(prepare,capture_output=True,encoding="utf-8",timeout=30)
assert prepared.returncode==0,prepared.stderr
records=[]
for stage,uid in (("admin",10002),("model",10003)):
    args=["docker","run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL",
        "--security-opt","no-new-privileges","--user",f"{uid}:{uid}","--memory","1g","--cpus","1","--pids-limit","64",
        "--tmpfs","/tmp:rw,noexec,nosuid,size=64m","--tmpfs",f"/state:rw,noexec,nosuid,size=256m,uid={uid},gid={uid},mode=0700"]
    mounts=[(ROOT/"packages","/app/packages",True),(ROOT/"specs","/app/specs",True),(ROOT/"migrations","/app/migrations",True),
        (ROOT/"runtime/g0/linux-bm/site","/usr/local/lib/python3.13/site-packages",True),
        (ROOT/"docs/evidence/kce013_uid_driver.py","/driver.py",True)]
    if stage=="admin":
        mounts += [(fixture/"backups","/backup",True),(fixture/"independent-keys/recovery-key.bin","/key-input",True),(base/"admin-output","/output",False)]
    else:mounts += [(base/"model-inbox","/inbox",False)]
    for path,dest,readonly in mounts:
        path=_root(path)
        assert path.is_relative_to(_root(ROOT))
        args += ["--mount",f"type=bind,src={path},dst={dest}"+(",readonly" if readonly else "")]
    args += ["--mount",f"type=volume,src={volume},dst=/private"+(",readonly" if stage=="model" else "")]
    args += [IMAGE,"python","-I","-B","/driver.py",stage]
    result=subprocess.run(args,cwd=ROOT,capture_output=True,encoding="utf-8",timeout=900)
    record=dict(stage=stage,uid=uid,command=args,exit_code=result.returncode,stdout=result.stdout,stderr=result.stderr)
    records.append(record)
    with (ROOT/"docs/evidence"/f"KCE-013-os-{stage}-{target.stem}.json").open("x",encoding="utf-8") as f:json.dump(record,f,ensure_ascii=False,indent=2)
    assert result.returncode==0,result.stderr[-3000:]
    record["result"]=json.loads(result.stdout)
with target.open("x",encoding="utf-8") as f:json.dump(dict(fixture=str(base),image=IMAGE,key_volume=volume,key_volume_retained=True,
    trusted_preparation=dict(command=prepare,exit_code=prepared.returncode),records=records,
    failed=sum(r["result"]["failed"] for r in records),scope="same physical Windows host; actual Linux nonroot process namespaces/mounts; no original sources or other domain mounted; not Windows multi-account or actual second device"),f,ensure_ascii=False,indent=2)
print(json.dumps(dict(failed=0,checks=sum(len(r["result"]["checks"]) for r in records))))
