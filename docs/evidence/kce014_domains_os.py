"""双合成域完整stdio/真实UID隔离；只用固定已审镜像，不拉取/删除卷。"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from g0_run import ENV
from mcp import Client, StdioServerParameters

IMAGE = "sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"
STAMP = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
BASE = ROOT / "runtime/kce014" / ("domains-os-"+STAMP)
VOLUMES = {suffix: {kind: f"kce014-{suffix}-{kind}-{STAMP}" for kind in ("domain", "inbox", "runtime", "private")} for suffix in ("a", "b")}
records = []
LINUX_DEPS_VOLUME = None


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def common(suffix, role):
    uid = {"reviewer": 10002, "gateway": 10001, "model": 10003}[role]
    gid = 10003 if role == "model" else 10001
    args = ["run", "--rm", "--pull", "never", "-i", "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", f"{uid}:{gid}", "--memory", "1g", "--cpus", "1", "--pids-limit", "64",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m", "--tmpfs", f"/state:rw,noexec,nosuid,size=256m,uid={uid},gid={gid},mode=0700"]
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        args += ["--env", name+"="]
    args += ["--env", "HOME=/state/home", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONUTF8=1"]
    mounts = [(ROOT / "docs/evidence/kce014_domain_driver.py", "/driver.py")]
    if role != "model":
        mounts += [(ROOT / "packages", "/app/packages"), (ROOT / "specs", "/app/specs"),
            (ROOT / "migrations", "/app/migrations"), (ROOT / "scripts", "/app/scripts")]
        if LINUX_DEPS_VOLUME is None:
            mounts.append((ROOT / "runtime/g0/linux-bm/site", "/usr/local/lib/python3.13/site-packages"))
    for source, target in mounts:
        assert source.resolve().is_relative_to(ROOT.resolve())
        args += ["--mount", f"type=bind,src={source},dst={target},readonly"]
    if role != "model" and LINUX_DEPS_VOLUME is not None:
        args += ["--mount", f"type=volume,src={LINUX_DEPS_VOLUME},dst=/usr/local/lib/python3.13/site-packages,readonly"]
    volumes = VOLUMES[suffix]
    if role == "model":
        args += ["--mount", f"type=volume,src={volumes['inbox']},dst=/inbox", "--mount", f"type=volume,src={volumes['private']},dst=/private,readonly"]
    else:
        args += ["--mount", f"type=volume,src={volumes['domain']},dst=/domain" + (",readonly" if role == "gateway" else ""),
                 "--mount", f"type=volume,src={volumes['inbox']},dst=/domain/knowledge/inbox"]
        if role == "gateway":
            args += ["--mount", f"type=volume,src={volumes['runtime']},dst=/domain/runtime"]
        else:
            args += ["--mount", f"type=volume,src={volumes['private']},dst=/private"]
    return [*args, IMAGE]


def run_stage(suffix, role, stage):
    command = ["docker", *common(suffix, role), "python", "-I", "-B", "/driver.py", stage, suffix]
    result = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8", timeout=600)
    record = dict(suffix=suffix, role=role, stage=stage, command=command, exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)
    save(BASE / f"{suffix}-{stage}.json", record)
    records.append(record)
    assert result.returncode == 0, result.stderr[-2000:]
    record["result"] = json.loads(result.stdout)
    assert record["result"]["failed"] == 0
    print(json.dumps(dict(domain=suffix, stage=stage, checks=len(record["result"]["checks"]), failed=0)), flush=True)
    return record["result"]


def prepare():
    BASE.mkdir(parents=True)
    save(BASE / "volumes.json", VOLUMES)
    save(BASE / "input-selection.json", dict(linux_deps_volume=LINUX_DEPS_VOLUME,
        linux_dependencies=dict(mount_type="volume" if LINUX_DEPS_VOLUME else "bind",
            source=LINUX_DEPS_VOLUME or str(ROOT / "runtime/g0/linux-bm/site"),
            target="/usr/local/lib/python3.13/site-packages", readonly=True)))
    for suffix, volumes in VOLUMES.items():
        for volume in volumes.values():
            result = subprocess.run(["docker", "volume", "create", volume], cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8", timeout=30)
            assert result.returncode == 0
        args = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--cap-add", "CHOWN", "--security-opt", "no-new-privileges"]
        for kind, target in (("domain", "/domain"), ("inbox", "/inbox"), ("runtime", "/runtime"), ("private", "/private")):
            args += ["--mount", f"type=volume,src={volumes[kind]},dst={target}"]
        code = ("from pathlib import Path;import os;"
            "rows=[('/domain',10002,10001,0o750),('/domain/knowledge',10002,10001,0o750),('/domain/knowledge/inbox',10002,10001,0o750),"
            "('/domain/runtime',10002,10001,0o750),('/inbox',10003,10001,0o770),('/runtime',10001,10001,0o700),('/private',10002,10001,0o700)];"
            "[Path(p).mkdir(parents=True,exist_ok=True) for p,*_ in rows];"
            "[(os.chmod(p,mode),os.chown(p,uid,gid)) for p,uid,gid,mode in sorted(rows,key=lambda r:len(r[0]),reverse=True)]")
        args += [IMAGE, "python", "-I", "-B", "-c", code]
        result = subprocess.run(args, cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8", timeout=30)
        save(BASE / f"{suffix}-prepare.json", dict(command=args, exit_code=result.returncode, stderr=result.stderr))
        assert result.returncode == 0, result.stderr


async def probe(suffix, meta, other, *, revoked=False):
    records = []
    args = [*common(suffix, "gateway"), "python", "-I", "-B", "/app/scripts/kce-mcp.py", "--config", "/domain/deployment.yaml"]
    checks = {}
    async with Client(StdioServerParameters(command="docker", args=args, env=ENV), mode="legacy", read_timeout_seconds=180) as client:
        tools = await client.list_tools()
        checks["only-six-tools"] = len(tools.tools) == 6 and not any("publish" in tool.name or "execute" in tool.name for tool in tools.tools)
        async def call(name, arguments):
            result = await client.call_tool(name, arguments)
            payload = result.structured_content
            assert isinstance(payload, dict)
            serialized = json.dumps(result.model_dump(mode="json"))
            records.append(dict(tool=name, result=result.model_dump(mode="json")))
            assert other["marker"] not in serialized and other["capability_marker"] not in serialized
            return payload
        own = await call("kb_read", dict(id=meta["approved"]["id"]))
        checks["own-read-state"] = (not own["ok"] and own["error"]["code"] == "FORBIDDEN") if revoked else own["ok"] and meta["marker"] in own["data"]["content"]
        cross = await call("kb_read", dict(id=other["approved"]["id"]))
        checks["other-id-denied"] = not cross["ok"] and cross["error"]["code"] == "FORBIDDEN"
        wrong = await call("kb_read", dict(id=meta["approved"]["id"], domain_id=other["domain"]))
        checks["cannot-switch-domain"] = not wrong["ok"] and wrong["error"]["code"] == "INVALID_ARGUMENT"
        cross_search = await call("kb_search", dict(query=other["marker"]))
        checks["other-query-empty"] = cross_search["ok"] and not cross_search["data"]["hits"]
        forged = await call("kb_read", dict(id="KB-KCE014-MODEL-FORGED"))
        checks["model-forged-verified-denied"] = not forged["ok"] and forged["error"]["code"] == "FORBIDDEN"
        forged_search = await call("kb_search", dict(query="FORGED_REVIEW_MUST_NOT_BE_VISIBLE"))
        checks["inbox-excluded-from-formal-search"] = forged_search["ok"] and not forged_search["data"]["hits"]
        if not revoked:
            own_search = await call("kb_search", dict(query=meta["marker"]))
            checks["own-search-hit"] = own_search["ok"] and any(hit["id"] == meta["approved"]["id"] for hit in own_search["data"]["hits"])
            discovered = await call("cap_discover", dict(task="domainproof"))
            plan = await call("cap_compose", dict(task="domainproof"))
            described = await call("cap_describe", dict(plan_id=plan["data"]["plan_id"], capability_id="skill.synthetic", version="0.1.0"))
            checks["own-capability-only"] = discovered["ok"] and plan["ok"] and described["ok"] and meta["capability_marker"] in json.dumps(described)
    report = dict(domain=suffix, revoked=revoked, command=["docker", *args], checks=checks, records=records, failed=sum(not v for v in checks.values()))
    save(BASE / f"{suffix}-stdio-{'revoked' if revoked else 'active'}.json", report)
    assert report["failed"] == 0
    print(json.dumps(dict(domain=suffix, stage="stdio-revoked" if revoked else "stdio-active", checks=len(checks), failed=0)), flush=True)
    return report


def main():
    global LINUX_DEPS_VOLUME
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", nargs="?", default="initial")
    parser.add_argument("--linux-deps-volume")
    options = parser.parse_args()
    if options.linux_deps_volume is not None and not re.fullmatch(r"kce014-linux-deps-[0-9]{14}", options.linux_deps_volume):
        parser.error("--linux-deps-volume must be kce014-linux-deps- followed by 14 digits")
    LINUX_DEPS_VOLUME = options.linux_deps_volume
    phase = options.phase
    assert phase.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-domains-os-20261202.json" if phase == "initial"
        else "docs/evidence/KCE-014-domains-os-"+phase+"-20261202.json")
    assert not destination.exists()
    inputs = sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "specs").glob("*.json"))
    inputs += [ROOT / name for name in ("scripts/kce-mcp.py", "docs/evidence/kce014_domain_driver.py", "docs/evidence/kce014_domains_os.py")]
    before = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
    prepare()
    metas = {}
    for suffix in ("a", "b"):
        metas[suffix] = run_stage(suffix, "reviewer", "bootstrap")["meta"]
        run_stage(suffix, "gateway", "index")
        run_stage(suffix, "model", "model")
    probes = [asyncio.run(probe(suffix, metas[suffix], metas["b" if suffix == "a" else "a"])) for suffix in ("a", "b")]
    run_stage("a", "reviewer", "revoke")
    probes.append(asyncio.run(probe("a", metas["a"], metas["b"], revoked=True)))
    # A撤权不改变B，B先前回复和后续事件/批准域仍独立；不重新激活A。
    for suffix in ("a", "b"):
        run_stage(suffix, "gateway", "inspect")
    report = dict(fixture=str(BASE), image=IMAGE, volumes=VOLUMES, volumes_retained=True,
        linux_deps_volume=LINUX_DEPS_VOLUME, input_selection=json.loads((BASE / "input-selection.json").read_text(encoding="utf-8")),
        stages=records, probes=probes,
        source_sha256=before,
        input_unchanged=all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest for name, digest in before.items()),
        failed=sum(record["result"]["failed"] for record in records)+sum(probe["failed"] for probe in probes),
        scope="同一物理Windows宿主的两个独立Linux沙箱、实际UID/挂载、完整stdio六工具；合成凭据；非Windows多账号、第二硬件、真实模型完整执行链或企业认证")
    save(destination, report)
    assert report["input_unchanged"]
    print(json.dumps(dict(report=str(destination), failed=report["failed"])), flush=True)


if __name__ == "__main__":
    main()
