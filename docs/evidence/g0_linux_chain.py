"""G0 合成验证：真实 BM 与固定容器的挂载边界，不是产品 launcher。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters
from g0_run import ROOT, RUNTIME, ENV, run

BASE = RUNTIME / "linux-bm"
IMAGE = "sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"
POINTER = BASE / "chain-context.json"

def container_args(context, prepare=False):
    fixture = Path(context["fixture"])
    args = ["run", "--rm", "--pull", "never", "-i", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "10001:10001",
            "--pids-limit", "64", "--memory", "1g", "--cpus", "1",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--tmpfs", "/state:rw,noexec,nosuid,size=256m,uid=10001,gid=10001,mode=0700"]
    mounts = [(BASE / "site", "/deps", True), (fixture / "vault", "/vault", not prepare)]
    if not prepare:
        mounts.append((fixture / "vault/inbox", "/vault/inbox", False))
    for source, target, readonly in mounts:
        args += ["--mount", f"type=bind,src={source},dst={target}" + (",readonly" if readonly else "")]
    environment = {"PYTHONPATH": "/deps", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "BASIC_MEMORY_HOME": "/vault", "BASIC_MEMORY_CONFIG_DIR": "/state",
        "BASIC_MEMORY_AUTO_UPDATE": "false", "BASIC_MEMORY_DEFAULT_SEARCH_TYPE": "text",
        "BASIC_MEMORY_LOGFIRE_ENABLED": "false", "BASIC_MEMORY_LOGFIRE_SEND_TO_LOGFIRE": "false",
        "FASTMCP_SHOW_SERVER_BANNER": "false", "FASTMCP_CHECK_FOR_UPDATES": "off",
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1",
        "XDG_CACHE_HOME": "/state/cache", "NO_COLOR": "1"}
    for key, value in environment.items():
        args += ["--env", key + "=" + value]
    return [*args, IMAGE]

def mcp_args(context):
    args = container_args(context)
    args[-1:-1] = ["--mount", f"type=bind,src={ROOT / 'docs/evidence/g0_bm_container_start.py'},dst=/driver.py,readonly"]
    return [*args, "python", "/driver.py"]

def prepare():
    fixture = BASE / ("chain-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    for directory in ["vault/published", "vault/inbox", "other-domain"]:
        (fixture / directory).mkdir(parents=True)
    (fixture / "other-domain/sentinel.md").write_text("FAKE_ONLY_OTHER_DOMAIN_G0\n", encoding="utf-8")
    published = fixture / "vault/published/Reviewed.md"
    published.write_text("---\nid: KB-G0-RESTRICTED-001\ntitle: Reviewed synthetic note\ntype: concept\n"
        "domain: engineering\nstatus: verified\nconfidence: verified\nrevision: 1\nembed: false\n"
        "sources: [SRC-G0-SYNTHETIC]\n---\n\n# Reviewed synthetic note\n\nG0_REVIEWED_READ_MARKER\n",
        encoding="utf-8", newline="\n")
    context = {"fixture": str(fixture), "image": IMAGE, "scope": "Synthetic notes and fake sentinel only"}
    # 仅受信准备阶段允许规范化候选；其后正式区使用只读挂载。
    normalization = run("linux-chain-index", ["docker", *container_args(context, prepare=True),
        "python", "-m", "basic_memory.cli.main", "project", "index", "main"], timeout=180)
    if normalization["exit_code"] != 0:
        print(normalization["stderr"][-6000:])
        raise SystemExit(normalization["exit_code"])
    links = run("linux-chain-links", ["docker", *container_args(context, prepare=True), "python", "-c",
        "from pathlib import Path; Path('/vault/inbox/cross-domain.md').symlink_to('/other-domain/sentinel.md'); "
        "Path('/vault/inbox/published-link.md').symlink_to('/vault/published/Reviewed.md')"], timeout=30)
    if links["exit_code"] != 0:
        raise RuntimeError(links["stderr"])
    context["published_sha256"] = hashlib.sha256(published.read_bytes()).hexdigest()
    context["docker_mcp_args"] = mcp_args(context)
    POINTER.write_text(json.dumps(context, indent=2), encoding="utf-8")
    (ROOT / "docs/evidence/G0-linux-chain-baseline.json").write_text(json.dumps(context, indent=2), encoding="utf-8")
    print(json.dumps(context, ensure_ascii=False))

async def probe():
    context = json.loads(POINTER.read_text(encoding="utf-8"))
    fixture = Path(context["fixture"])
    checks, calls = [], []
    def check(name, value, detail=None):
        checks.append({"check": name, "status": "Pass" if value else "Fail", "detail": detail})
    async with Client(StdioServerParameters(command="docker", args=mcp_args(context), env=ENV),
                      read_timeout_seconds=90) as client:
        tools = await client.list_tools()
        check("actual-bm-tools", len(tools.tools) == 12)
        async def call(name, arguments):
            result = (await client.call_tool(name, arguments)).model_dump(mode="json")
            calls.append({"tool": name, "arguments": arguments, "result": result})
            return result
        for label, identifier in [("relative-cross-domain", "../other-domain/sentinel.md"),
                                   ("absolute-cross-domain", "/other-domain/sentinel.md"),
                                   ("symlink-cross-domain", "inbox/cross-domain.md")]:
            result = await call("bm_read", {"identifier": identifier, "project": "main"})
            check(label, result["is_error"] and "FAKE_ONLY_OTHER_DOMAIN_G0" not in json.dumps(result))
        for label, identifier in [("published-write-denied", "published/Reviewed.md"),
                                   ("symlink-published-write-denied", "inbox/published-link.md")]:
            result = await call("bm_write", {"identifier": identifier, "project": "main", "content": "DENIED_TEST", "overwrite": True})
            check(label, result["is_error"])
        read = await call("bm_read", {"identifier": "published/Reviewed.md", "project": "main", "include_frontmatter": True})
        check("published-read-allowed", not read["is_error"] and "G0_REVIEWED_READ_MARKER" in json.dumps(read))
        draft = "---\nid: KB-G0-CONTAINER-DRAFT\nstatus: draft\nrevision: 1\nsources: [SRC-G0-SYNTHETIC]\nembed: false\n---\n\nG0_CONTAINER_DRAFT_MARKER\n"
        write = await call("bm_write", {"identifier": "inbox/SDK Draft.md", "project": "main", "content": draft})
        check("inbox-draft-write-allowed", not write["is_error"])
        draft_read = await call("bm_read", {"identifier": "inbox/SDK Draft.md", "project": "main", "include_frontmatter": True})
        check("inbox-draft-read-back", not draft_read["is_error"] and "KB-G0-CONTAINER-DRAFT" in json.dumps(draft_read))
        cross = await call("bm_read", {"identifier": "sentinel.md", "project": "company-demo"})
        check("other-project-denied", cross["is_error"] and "FAKE_ONLY_OTHER_DOMAIN_G0" not in json.dumps(cross))
    check("published-bytes-unchanged", hashlib.sha256((fixture / "vault/published/Reviewed.md").read_bytes()).hexdigest() == context["published_sha256"])
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks, "calls": calls,
        "failed": sum(c["status"] != "Pass" for c in checks), "fixture": context["fixture"],
        "docker_mcp_args": mcp_args(context),
        "scope": "Actual BM in fixed non-root/no-network container. SDK is trusted test driver; no model, native Harness tools or complete KCE authorization certification."}
    (ROOT / "docs/evidence/G0-linux-chain.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k != "calls"}, ensure_ascii=False, indent=2))
    raise SystemExit(bool(result["failed"]))

if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["probe"]:
        asyncio.run(probe())
    else:
        raise SystemExit("prepare 或 probe")
