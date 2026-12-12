"""真实容器超时兜底，以及客户端异常出口的确定性分支验证。"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kce014_public_index_host as host


def main():
    host.BASE = host.ROOT / "runtime/kce014" / ("container-lifecycle-"+host.STAMP)
    host.BASE.mkdir()
    source_names = ["docs/evidence/kce014_public_index_host.py", "docs/evidence/kce014_container_lifecycle.py"]
    hashes = {name: hashlib.sha256((host.ROOT/name).read_bytes()).hexdigest() for name in source_names}
    checks = {}
    # PID1 stays alive after the launcher exits. The grandchild is deliberately alive at timeout.
    launcher = "import subprocess; p=subprocess.Popen(['python','-I','-c','import time;time.sleep(600)'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);print(p.pid,flush=True)"
    payload = ("import subprocess,time,os,json; p=subprocess.run(['python','-I','-c',"+repr(launcher)+"],capture_output=True,text=True);"
               "child=int(p.stdout);os.kill(child,0);print(json.dumps(dict(launcher_exit=p.returncode,child=child,child_alive=True)),flush=True);time.sleep(600)")
    created = host.run(["create", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges", "--user", "10002:10002", "--pids-limit", "16",
                        "--memory", "128m", host.IMAGE, "python", "-I", "-u", "-c", payload])
    assert created.returncode == 0
    cid = created.stdout.strip()
    host.save(host.BASE / "ownership.json", dict(cid=cid, command="fixed synthetic timeout fixture"))
    # start_owned is responsible for termination even when attach times out.
    try:
        host.start_owned(cid, 3)
        checks["actual-timeout-raised"] = False
    except subprocess.TimeoutExpired:
        checks["actual-timeout-raised"] = True
    state = host.stopped(cid)
    logs = host.run(["logs", cid])
    observed = json.loads(logs.stdout)
    checks["launcher-exited-child-still-alive"] = logs.returncode == 0 and observed["launcher_exit"] == 0 and observed["child_alive"] is True and observed["child"] > 1
    checks["whole-container-stopped"] = not state["Running"] and state["Pid"] == 0
    checks["container-preserved"] = host.run(["inspect", cid]).returncode == 0

    # Branch tests are explicit mocks, not additional OS cancellation evidence.
    for label, failure in (("client-nonzero", None), ("python-cancel", KeyboardInterrupt())):
        commands = []
        def fake(arguments, timeout=30):
            commands.append(arguments)
            if arguments[0] == "start":
                if failure is not None:
                    raise failure
                return subprocess.CompletedProcess(arguments, 1, "", "synthetic client disconnected")
            if arguments[0] == "inspect":
                return subprocess.CompletedProcess(arguments, 0, json.dumps({"Running": True}), "")
            return subprocess.CompletedProcess(arguments, 0, "", "")
        fake_cid = label+"-synthetic"
        with patch.object(host, "run", fake), patch.object(host, "stopped", return_value={"Running": False}):
            try:
                host.start_owned(fake_cid, 1)
            except KeyboardInterrupt:
                pass
        checks[label+"-kills-owned-container"] = ["kill", fake_cid] in commands
    calls = []
    def bad_inspect(arguments, timeout=30):
        calls.append(arguments)
        if arguments[0] == "inspect":
            raise ValueError("synthetic inspect parse failure")
        return subprocess.CompletedProcess(arguments, 0, "", "")
    with patch.object(host, "run", bad_inspect), patch.object(host, "stopped", return_value={"Running": False}):
        host.start_owned("inspect-failure-synthetic", 1)
    checks["inspect-error-still-kills"] = ["kill", "inspect-failure-synthetic"] in calls
    calls.clear()
    def cancel_inspect(arguments, timeout=30):
        calls.append(arguments)
        if arguments[0] == "inspect":
            raise KeyboardInterrupt()
        return subprocess.CompletedProcess(arguments, 0, "", "")
    with patch.object(host, "run", cancel_inspect), patch.object(host, "stopped", return_value={"Running": False}):
        try:
            host.start_owned("inspect-cancel-synthetic", 1)
            checks["cleanup-cancellation-propagates"] = False
        except KeyboardInterrupt:
            checks["cleanup-cancellation-propagates"] = ["kill", "inspect-cancel-synthetic"] in calls
    checks["source-unchanged"] = all(hashlib.sha256((host.ROOT/name).read_bytes()).hexdigest() == value for name,value in hashes.items())
    result = dict(checks=checks, failed=sum(not v for v in checks.values()), cid=cid, state=state, source_sha256=hashes,
                  scope="actual Linux container timeout with child; client nonzero/KeyboardInterrupt/inspect error are isolated mocked branches, not OS signal certification")
    host.save(host.BASE / "result.json", result)
    host.save(host.ROOT / "docs/evidence" / ("KCE-014-container-lifecycle-"+host.STAMP+".json"), result)
    print(json.dumps(result))
    assert result["failed"] == 0


if __name__ == "__main__":
    main()
