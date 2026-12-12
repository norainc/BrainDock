"""新合成域、固定镜像与已审依赖的真实双 UID 发布边界。"""
from datetime import datetime, timezone
import json
from pathlib import Path

from g0_run import ROOT, run
from g0_linux_chain import IMAGE, BASE as DEPENDENCY_BASE

base = ROOT / "runtime/kce007" / datetime.now(timezone.utc).strftime("uid-%Y%m%dT%H%M%S")
vault = base / "vault"
vault.mkdir(parents=True)
results = []
for stage, uid in (("bootstrap", 10002), ("model", 10003), ("agent-negative", 10001), ("review", 10002),
                   ("read", 10001), ("revoke", 10002), ("read-revoked", 10001)):
    args = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", str(uid) + ":10001",
        "--memory", "1g", "--cpus", "1", "--pids-limit", "64",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--tmpfs", f"/state:rw,noexec,nosuid,size=256m,uid={uid},gid=10001,mode=0700"]
    mounts = [(ROOT / "packages", "/app/packages", True), (ROOT / "specs", "/app/specs", True),
        (DEPENDENCY_BASE / "site", "/usr/local/lib/python3.13/site-packages", True),
        (ROOT / "docs/evidence/kce007_uid_driver.py", "/driver.py", True)]
    if stage == "model":
        mounts.append((vault / "inbox", "/inbox", False))
    else:
        mounts.append((vault, "/vault", uid == 10001))
    if uid == 10001:
        mounts.append((vault / "inbox", "/vault/inbox", False))
    for source, target, readonly in mounts:
        args += ["--mount", f"type=bind,src={source},dst={target}" + (",readonly" if readonly else "")]
    args += [IMAGE, "python", "-I", "-B", "-X", "utf8", "-c",
             "import runpy,sys;sys.path.insert(0,'/app/packages');sys.argv=['/driver.py',sys.argv[1]];runpy.run_path('/driver.py',run_name='__main__')", stage]
    record = run("KCE-007-uid-" + stage, args, timeout=240)
    if record["exit_code"]:
        print(record["stderr"][-6000:])
        raise SystemExit(record["exit_code"])
    result = json.loads(record["stdout"])
    results.append(result)
    print(stage + ": " + str(len(result["checks"])) + " checks", flush=True)
    output = dict(fixture=str(base), image=IMAGE, stages=results,
        failed=sum(result["failed"] for result in results),
        scope="Real POSIX UID 10003 model execution namespace with inbox only, UID 10001 trusted contributor/read gateway with formal/control RO, UID 10002 reviewer RW. No network/Docker socket/capabilities. Synthetic data; not an actual authenticated Harness or Windows multi-account certification.")
    (ROOT / "docs/evidence/KCE-007-os-boundary-progress.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
(ROOT / "docs/evidence/KCE-007-os-boundary.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
raise SystemExit(bool(output["failed"]))
