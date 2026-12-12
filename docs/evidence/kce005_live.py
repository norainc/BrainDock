"""KCE-005 真实接口验证：新建合成 Vault；不接真实资料、不产生 Git 提交。"""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from mcp import Client, StdioServerParameters
import yaml
from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter, ReadGrant
from kce_core.reconciliation import reconcile, require_clean_git
from g0_linux_chain import container_args, mcp_args
from g0_run import ENV, run

EVIDENCE = ROOT / "docs/evidence"
BASE = ROOT / "runtime/kce005" / datetime.now(timezone.utc).strftime("live-%Y%m%dT%H%M%S")
checks = []


def check(name, passed, details=None):
    checks.append(dict(name=name, passed=bool(passed), details=details))
    print(name + ": " + ("Pass" if passed else "Fail"), flush=True)
    (EVIDENCE / "KCE-005-live-progress.json").write_text(json.dumps(dict(fixture=str(BASE), checks=checks), indent=2) + "\n", encoding="utf-8")


async def execute(name, command):
    result = await asyncio.to_thread(run, "KCE-005-" + name, command, timeout=180)
    if result["exit_code"]:
        raise RuntimeError(name + ": command failed, inspect saved receipt")
    return result


def metadata(identifier, status="draft"):
    return dict(id=identifier, title="Synthetic KCE Adapter", type="concept", domain="engineering",
                topics=[], scope="personal", sensitivity="private", status=status, confidence="supported",
                revision=1, created_at="2026-11-30", updated_at="2026-11-30", summary="Synthetic only",
                sources=["SRC-SYNTHETIC"], related=[], project_refs=[], embed=False)


def document(identifier, status="draft"):
    return "---\n" + yaml.safe_dump(metadata(identifier, status)) + "---\n\n# Synthetic\n\nKCE_ADAPTER_SYNTHETIC_MARKER\n"


async def rejected(name, code, awaitable):
    try:
        await awaitable
    except KCEError as error:
        check(name, error.code == code, dict(code=error.code))
    else:
        check(name, False, "request unexpectedly succeeded")


async def main():
    BASE.mkdir(parents=True)
    vault = BASE / "vault"
    (vault / "wiki").mkdir(parents=True)
    (vault / "inbox").mkdir()
    path = vault / "wiki/reviewed.md"
    path.write_bytes(document("KB-LIVE-APPROVED", "verified").encode("utf-8"))
    context = {"fixture": str(BASE)}
    # 受信准备时执行 BM 规范化；批准 hash 在此之后冻结。
    await execute("live-normalize", ["docker", *container_args(context, prepare=True), "python", "-m", "basic_memory.cli.main", "project", "index", "main"])
    raw = path.read_bytes()
    grant = ReadGrant("synthetic", "KB-LIVE-APPROVED", "wiki/reviewed.md", 1,
                      hashlib.sha256(raw).hexdigest(), 1, "synthetic-reviewer")
    current = [grant]
    async with Client(StdioServerParameters(command="docker", args=mcp_args(context), env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        backend = BasicMemoryMCP(client, project="main", timeout=30)
        adapter = KnowledgeAdapter(vault, "synthetic", backend, lambda identifier: current[0] if identifier == grant.id else None)
        read = await adapter.read(grant.id)
        check("real-bm-approved-read", read["checksum"] == grant.sha256 and read["revision"] == 1)
        await rejected("reject-formal-write-before-bm", "FORBIDDEN", adapter.create_draft("wiki/reviewed.md", document("KB-LIVE-DRAFT")))
        await rejected("reject-unapproved-read", "FORBIDDEN", adapter.read("other-domain"))
        draft = await adapter.create_draft("inbox/new.md", document("KB-LIVE-DRAFT"))
        check("real-bm-draft-persisted", draft["state"] == "persisted" and (vault / "inbox/new.md").is_file())
        await rejected("draft-not-a-formal-read", "FORBIDDEN", adapter.read("KB-LIVE-DRAFT"))
        await rejected("create-only-conflict", "CONFLICT", adapter.create_draft("inbox/new.md", document("KB-LIVE-DRAFT")))
        # 可信测试驱动通过公开接口复现 DB 接受而正式文件不变的历史失败。
        poison = await client.call_tool("bm_write", {"identifier": "wiki/reviewed.md", "project": "main",
            "content": "SYNTHETIC_DERIVED_POISON", "overwrite": True, "output_format": "json"})
        check("raw-bm-pollution-precondition-reproduced", not poison.is_error and path.read_bytes() == raw)
        await rejected("adapter-refuses-actual-derived-poison", "STALE_INDEX", adapter.read(grant.id))
        current[0] = None
        await rejected("revoked-grant-denied", "FORBIDDEN", adapter.read(grant.id))
    # 新派生状态从只读 Markdown 执行公开 index；不触碰内部 DB。
    current[0] = grant
    async with Client(StdioServerParameters(command="docker", args=mcp_args(context), env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        adapter = KnowledgeAdapter(vault, "synthetic", BasicMemoryMCP(client, project="main", timeout=30),
                                   lambda identifier: current[0] if identifier == grant.id else None)
        read = await adapter.read(grant.id)
        check("fresh-public-index-restores-authority-read", read["checksum"] == grant.sha256 and path.read_bytes() == raw)
        path.unlink()  # 只删除本次可丢弃夹具，用于即时失效负测。
        await rejected("physical-delete-denied-immediately", "FORBIDDEN", adapter.read(grant.id))

    await git_probe()


async def git_probe():
    clone = BASE / datetime.now(timezone.utc).strftime("git-copy-%H%M%S")
    remote = ROOT / "runtime/g0/obsidian-loop/remote.git"
    await execute("git-local-clone", ["git", "-c", "core.autocrlf=false", "clone", "--no-hardlinks", str(remote), str(clone)])
    await execute("git-sparse-canonical-note", ["git", "-C", str(clone), "sparse-checkout", "set", "--no-cone", "/G0 Obsidian Loop.md", "/.gitattributes", "/.gitignore"])
    revision = require_clean_git(clone)
    check("existing-local-git-revision-no-new-commit", revision == "93229a68eba13f65ab669d844a46e13706061fd1")
    (clone / "inbox").mkdir(exist_ok=True)
    git_context = {"fixture": str(BASE / "git-container")}
    # container_args 要求 fixture/vault，链接宿主目录不会作为容器安全边界。
    # 直接替换已审 mount 的源；不暴露 Docker socket 或额外域。
    def git_args():
        args = container_args({"fixture": str(BASE / "git-container")})
        return [value.replace(str(BASE / "git-container/vault"), str(clone)) for value in args]
    async def index_git():
        await execute("git-public-index", ["docker", *git_args(), "python", "-m", "basic_memory.cli.main", "project", "index", "main"])
    indexed = await reconcile(clone, index_git, require_git=True)
    check("git-synced-canonical-file-index-unchanged", indexed["state"] == "indexed" and indexed["note_count"] == 1)
    copy_note = clone / "G0 Obsidian Loop.md"
    copied_hash = hashlib.sha256(copy_note.read_bytes()).hexdigest()
    check("prior-obsidian-revision-and-hash-retained", copied_hash == "0d2ed41ba826187f6a869ebef6a5d3dfa3f0055d3bdb81f38b6d88b0dd7771ca")
    copy_note.write_bytes(copy_note.read_bytes() + b"\nSYNTHETIC_LOCAL_CHANGE\n")
    invoked = []
    async def forbidden_index():
        invoked.append(True)
    await rejected("dirty-git-stops-before-index", "CONFLICT", reconcile(clone, forbidden_index, require_git=True))
    check("dirty-git-keeps-local-data", not invoked and copy_note.read_bytes().endswith(b"SYNTHETIC_LOCAL_CHANGE\n"))
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), checks=checks,
                  failed=sum(not item["passed"] for item in checks), fixture=str(BASE),
                  scope="Synthetic real BM 1.0.0 / fixed no-network non-root container; local Git clone of existing G0 commit only. No model, remote credentials, new commit or complete publication/OS security certification.")
    (EVIDENCE / "KCE-005-live.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(bool(result["failed"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--resume-git"]:
        progress = json.loads((EVIDENCE / "KCE-005-live-progress.json").read_text(encoding="utf-8"))
        BASE = Path(progress["fixture"]).resolve()
        assert BASE.is_relative_to(ROOT / "runtime/kce005") and BASE.is_dir()
        checks = progress["checks"]
        assert len(checks) == 11 and all(item["passed"] for item in checks)
        asyncio.run(git_probe())
    else:
        asyncio.run(main())
