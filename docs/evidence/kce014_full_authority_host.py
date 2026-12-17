"""仅调度本次1k合成准备；复用已负测的CID生命周期，未知结果不重试。"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
import kce014_public_index_host as host


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--linux-deps-volume")
    options = parser.parse_args()
    if options.linux_deps_volume is not None and not re.fullmatch(r"kce014-linux-deps-[0-9]{14}", options.linux_deps_volume):
        parser.error("--linux-deps-volume must be kce014-linux-deps- followed by 14 digits")
    linux_deps_volume = options.linux_deps_volume
    host.BASE = ROOT / "runtime/kce014" / ("full-authority-linux-"+host.STAMP)
    host.BASE.mkdir()
    volume = "kce014-full-authority-"+host.STAMP.lower()
    assert host.run(["volume", "create", volume]).returncode == 0
    init_args = ["create", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                 "--cap-add", "CHOWN", "--security-opt", "no-new-privileges",
                 "--mount", f"type=volume,src={volume},dst=/data", host.IMAGE,
                 "python", "-I", "-c", "import os;os.chmod('/data',0o700);os.chown('/data',10002,10002)"]
    created = host.run(init_args)
    assert created.returncode == 0
    init_id = created.stdout.strip()
    assert len(init_id) == 64 and all(c in "0123456789abcdef" for c in init_id)
    host.save(host.BASE / "ownership-init.json", dict(cid=init_id, volume=volume, linux_deps_volume=linux_deps_volume, command=init_args))
    result = host.start_owned(init_id, 30)
    assert result.returncode == 0 and host.stopped(init_id)["ExitCode"] == 0
    args = ["create", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "10002:10002", "--pids-limit", "128",
            "--memory", "3g", "--cpus", "2", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
            "--env", "HOME=/data/home", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONUTF8=1",
            "--mount", f"type=volume,src={volume},dst=/data"]
    original = ROOT / "runtime/kce009/eval-20261201T084549"
    mounts = [(ROOT / "packages", "/app/packages"), (ROOT / "specs", "/app/specs"),
              (ROOT / "migrations", "/app/migrations"), (ROOT / "scripts", "/app/scripts"),
              (ROOT / "examples", "/app/examples"),
              (ROOT / "runtime/g0/linux-bm/site", "/usr/local/lib/python3.13/site-packages"),
              (original / "vault/published", "/original/vault/published"),
              (original / "KCE-009-tasks.json", "/original/KCE-009-tasks.json"),
              (ROOT / "docs/evidence/KCE-014-frozen-input-20261202.json", "/frozen.json"),
              (ROOT / "runtime/kce014/authority-eval-20261202T070644/capabilities", "/capabilities-source")]
    if linux_deps_volume is not None:
        mounts = [(source, target) for source, target in mounts if target != "/usr/local/lib/python3.13/site-packages"]
        args += ["--mount", f"type=volume,src={linux_deps_volume},dst=/usr/local/lib/python3.13/site-packages,readonly"]
    for name in ("kce014_public_index_probe.py", "kce014_full_authority_prepare.py"):
        mounts.append((ROOT / "docs/evidence" / name, "/evidence/"+name))
    for source, target in mounts:
        assert source.exists() and source.resolve().is_relative_to(ROOT.resolve())
        args += ["--mount", f"type=bind,src={source},dst={target},readonly"]
    sources = list((ROOT / "packages/kce_core").rglob("*.py"))+list((ROOT / "specs").glob("*.json"))
    sources += list((ROOT / "migrations").rglob("*.sql"))
    sources += [ROOT / "scripts/kce-mcp.py", ROOT / "examples/deployment.yaml", Path(__file__), Path(host.__file__)]
    sources += [p for p, _ in mounts if p.is_file()]
    before = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    args += [host.IMAGE, "python", "-I", "-B", "/evidence/kce014_full_authority_prepare.py"]
    created = host.run(args)
    assert created.returncode == 0
    cid = created.stdout.strip()
    assert len(cid) == 64 and all(c in "0123456789abcdef" for c in cid)
    host.save(host.BASE / "ownership.json", dict(cid=cid, volume=volume, linux_deps_volume=linux_deps_volume, command=args, source_sha256=before))
    print(json.dumps(dict(stage="owned-container-created", cid=cid, fixture=str(host.BASE), volume=volume)), flush=True)
    result = host.start_owned(cid, 14400)
    state = host.stopped(cid)
    host.save(host.BASE / "execution.json", dict(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr, state=state))
    assert result.returncode == 0 and state["ExitCode"] == 0, result.stderr[-2000:]
    # 输出仅固定冻结清单；全库复制需主agent下一步显式核对，不在此自动激活。
    copied = host.run(["cp", cid+":/data/frozen.json", str(host.BASE / "frozen.json")])
    assert copied.returncode == 0
    frozen = json.loads((host.BASE / "frozen.json").read_bytes())
    assert frozen["active_count"] == frozen["note_count"] == frozen["publication_count"] == 1000
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == value for p,value in before.items())
    host.save(host.BASE / "host-verified.json", dict(cid=cid, volume=volume, linux_deps_volume=linux_deps_volume, source_sha256=before,
              source_unchanged=True, stopped=True, frozen_sha256=hashlib.sha256((host.BASE / "frozen.json").read_bytes()).hexdigest()))
    print(json.dumps(dict(stage="prepared", fixture=str(host.BASE), active=1000)), flush=True)


if __name__ == "__main__":
    main()
