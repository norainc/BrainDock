"""固定镜像微验；先登记CID，未知结果终止整个owned容器，保留所有现场。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"
STAMP = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
BASE = ROOT / "runtime/kce014" / ("public-index-probe-"+STAMP)


def save(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def run(arguments, timeout=30):
    return subprocess.run(["docker", *arguments], cwd=ROOT, capture_output=True,
                          encoding="utf-8", timeout=timeout)


def stopped(cid):
    state = run(["inspect", "--format", "{{json .State}}", cid])
    assert state.returncode == 0
    data = json.loads(state.stdout)
    assert data["Running"] is False
    return data


def start_owned(cid, timeout):
    """所有出口都核整个容器；客户端退出不等于业务进程退出。"""
    lifecycle = dict(cid=cid, confirmed_stopped=False)
    try:
        return run(["start", "-a", cid], timeout=timeout)
    finally:
        try:
            state = run(["inspect", "--format", "{{json .State}}", cid])
            assert state.returncode == 0
            data = json.loads(state.stdout)
            if data["Running"]:
                killed = run(["kill", cid])
                lifecycle["kill_exit_code"] = killed.returncode
            lifecycle["state"] = stopped(cid)
            lifecycle["confirmed_stopped"] = True
        except BaseException as error:
            # A failed inspect cannot be treated as a stopped container either.
            killed = run(["kill", cid])
            lifecycle["kill_after_inspect_error"] = killed.returncode
            lifecycle["state"] = stopped(cid)
            lifecycle["confirmed_stopped"] = True
            if not isinstance(error, Exception):
                raise
        finally:
            save(BASE / (cid+"-lifecycle.json"), lifecycle)


def main():
    BASE.mkdir(parents=True)
    volume = "kce014-public-index-"+STAMP.lower()
    result = run(["volume", "create", volume])
    assert result.returncode == 0
    init = run(["create", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                "--cap-add", "CHOWN", "--security-opt", "no-new-privileges",
                "--mount", f"type=volume,src={volume},dst=/data", IMAGE,
                "python", "-I", "-c", "import os;os.chmod('/data',0o700);os.chown('/data',10002,10002)"])
    assert init.returncode == 0
    init_id = init.stdout.strip()
    assert len(init_id) == 64 and all(c in "0123456789abcdef" for c in init_id)
    save(BASE / "ownership-init.json", dict(cid=init_id, volume=volume))
    started = start_owned(init_id, 30)
    save(BASE / "init-execution.json", dict(exit_code=started.returncode, stdout=started.stdout, stderr=started.stderr,
                                           state=stopped(init_id)))
    assert started.returncode == 0 and stopped(init_id)["ExitCode"] == 0
    arguments = ["create", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                 "--security-opt", "no-new-privileges", "--user", "10002:10002", "--pids-limit", "128",
                 "--memory", "2g", "--cpus", "2", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
                 "--env", "HOME=/data/home", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONUTF8=1",
                 "--mount", f"type=volume,src={volume},dst=/data"]
    mounts = [(ROOT / "packages", "/app/packages"), (ROOT / "specs", "/app/specs"),
              (ROOT / "runtime/g0/linux-bm/site", "/usr/local/lib/python3.13/site-packages"),
              (ROOT / "docs/evidence/kce014_public_index_probe.py", "/driver.py"),
              (ROOT / "runtime/kce009/eval-20261201T084549/vault/published/KB-KCE009-0001.md", "/sample.md")]
    sources = [source for source, _ in mounts if source.is_file()]
    sources += list((ROOT / "packages/kce_core").rglob("*.py"))+list((ROOT / "specs").glob("*.json"))
    sources += [Path(__file__), ROOT / "scripts/kce-mcp.py", ROOT / "pyproject.toml"]
    before = {str(source): hashlib.sha256(source.read_bytes()).hexdigest() for source in sources}
    for source, target in mounts:
        assert source.resolve().is_relative_to(ROOT.resolve())
        arguments += ["--mount", f"type=bind,src={source},dst={target},readonly"]
    arguments += [IMAGE, "python", "-I", "-B", "/driver.py"]
    created = run(arguments)
    assert created.returncode == 0, created.stderr
    cid = created.stdout.strip()
    assert len(cid) == 64 and all(c in "0123456789abcdef" for c in cid)
    save(BASE / "ownership.json", dict(cid=cid, volume=volume, command=arguments, input_sha256=before))
    result = start_owned(cid, 900)
    state = stopped(cid)
    save(BASE / "execution.json", dict(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr, state=state))
    # Copy only the fixed synthetic microtest output; volume and containers remain intact.
    copied = run(["cp", cid+":/data/result.json", str(BASE / "result.json")])
    assert result.returncode == 0 and state["ExitCode"] == 0 and copied.returncode == 0, result.stderr[-1500:]
    report = json.loads((BASE / "result.json").read_bytes())
    report.update(fixture=str(BASE), cid=cid, volume=volume, stopped=not state["Running"], image=IMAGE,
                  driver_sha256=before, source_unchanged=all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == sha for p, sha in before.items()))
    save(ROOT / "docs/evidence" / ("KCE-014-public-index-probe-"+STAMP+".json"), report)
    assert report["failed"] == 0 and report["source_unchanged"]
    print(json.dumps(report))


if __name__ == "__main__":
    main()
