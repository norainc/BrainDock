"""KCE-008 实际固定 BM 公开接口；新合成 Vault，无模型或真实资料。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import yaml
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter, parse_note
from kce_core.publication.authority import PublicationAuthority
from kce_core.wiki import WikiService
from g0_linux_chain import container_args
from g0_run import ENV

BASE = ROOT / "runtime/kce008" / datetime.now(timezone.utc).strftime("live-%Y%m%dT%H%M%S")
checks = []


def check(name, passed):
    checks.append(dict(name=name, passed=bool(passed)))
    print(name + (": Pass" if passed else ": Fail"), flush=True)
    output = dict(fixture=str(BASE), checks=checks, failed=sum(not c["passed"] for c in checks),
        scope="Synthetic Windows KCE authority/public BM CLI and Linux BM MCP draft gateway; not actual model/Harness/Windows multi-account deployment certification.")
    (ROOT / "docs/evidence/KCE-008-live-progress.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


async def rejected(name, code, awaitable):
    try:
        await awaitable
    except KCEError as error:
        check(name, error.code == code)
    else:
        check(name, False)


def metadata(identifier):
    return dict(id=identifier, title="Synthetic Wiki", type="concept", domain="engineering", topics=[],
        scope="personal", sensitivity="private", status="draft", confidence="supported", revision=1,
        created_at="2026-12-01", updated_at="2026-12-01", summary="Synthetic only",
        sources=["SRC-SYNTHETIC"], related=[], project_refs=[], embed=False)


async def main():
    vault = BASE / "vault"
    for path in (vault / "inbox", vault / "wiki", BASE / "runtime"):
        path.mkdir(parents=True)
    body = "## Quick Knowledge\nSYNTHETIC_QUICK\n\n## Detailed Wiki\nSYNTHETIC_DETAIL_AND_LIMITS\n\n## Evidence\nSRC-SYNTHETIC"
    (vault / "inbox/seed.md").write_bytes(("---\n" + yaml.safe_dump(metadata("KB-WIKI-SEED")) + "---\n\n" + body).encode())
    authority = PublicationAuthority.bootstrap(vault, "synthetic-wiki")
    public = BasicMemoryCLI(vault, BASE / "runtime/bm")
    candidate = await asyncio.to_thread(authority.prepare, "inbox/seed.md", "wiki/seed.md", normalizer=public.normalize)
    published = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=public.index, backend=public)
    identifier = published["id"]
    formal_sha = hashlib.sha256((vault / "wiki/seed.md").read_bytes()).hexdigest()
    # 已审历史容器拓扑作为受信草稿网关；不向模型暴露原生 BM。
    args = container_args(dict(fixture=str(BASE)))
    args[-1:-1] = ["--env", "HOME=/state/home", "--env", "USERPROFILE=/state/home", "--mount",
        f"type=bind,src={ROOT / 'docs/evidence/g0_bm_container_start.py'},dst=/driver.py,readonly"]
    args += ["python", "/driver.py"]
    async with Client(StdioServerParameters(command="docker", args=args, env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        mcp = BasicMemoryMCP(client, project="main", timeout=45)
        class Composite:
            async def read(self, relative):
                return await (mcp.read(relative) if relative.startswith("inbox/") else public.read(relative))
            async def create(self, relative, content):
                return await mcp.create(relative, content)
        adapter = KnowledgeAdapter(vault, "synthetic-wiki", Composite(), authority.lookup, materialization_timeout=15)
        wiki = WikiService(adapter)
        quick = await wiki.read(identifier)
        check("real-quick-excludes-detail", "SYNTHETIC_QUICK" in quick["content"] and "SYNTHETIC_DETAIL" not in quick["content"])
        detail = await wiki.read(identifier, section="detail", revision=1)
        check("real-detail-version-and-hash", "SYNTHETIC_DETAIL" in detail["content"] and detail["checksum"] == formal_sha and detail["revision"] == 1)
        evidence = await wiki.read(identifier, section="evidence")
        check("real-evidence-source", "SRC-SYNTHETIC" in evidence["content"] and evidence["sources"] == ["SRC-SYNTHETIC"])
        await rejected("real-budget-rejects-without-truncation", "BUDGET_EXCEEDED", wiki.read(identifier, max_tokens=1))
        refs = [dict(id=identifier, revision=1, checksum=formal_sha)]
        capture = await wiki.capture("inbox/capture.md", metadata("KB-WIKI-CAPTURE"), content="SYNTHETIC_EXCERPT", source_refs=refs)
        check("real-capture-persisted-draft", capture["state"] == "persisted" and capture["status"] == "draft")
        derived = await wiki.distill("inbox/derived.md", metadata("KB-WIKI-DERIVED"), quick="SYNTHETIC_DERIVED_QUICK", detail="SYNTHETIC_DERIVED_LIMITS", source_refs=refs)
        derived_meta, derived_body = parse_note((vault / "inbox/derived.md").read_text(encoding="utf-8"))
        check("real-distill-versioned-evidence", derived["state"] == "persisted" and derived_meta["sources"] == [identifier]
            and derived_meta["related"] == [dict(type="derived_from", target=identifier, revision="1")] and formal_sha in derived_body)
        await rejected("real-draft-not-formal-section", "FORBIDDEN", wiki.read(derived["id"]))
        await rejected("real-capture-create-only", "CONFLICT", wiki.capture("inbox/capture.md", metadata("KB-WIKI-OTHER"), content="A", source_refs=refs))
        check("formal-bytes-unchanged-after-drafts", hashlib.sha256((vault / "wiki/seed.md").read_bytes()).hexdigest() == formal_sha)
        authority.revoke(identifier, expected_revision=1)
        await rejected("real-revoked-evidence-denied", "FORBIDDEN", wiki.read(identifier, section="evidence"))
        await rejected("real-revoked-source-distill-denied", "FORBIDDEN", wiki.distill("inbox/revoked.md", metadata("KB-WIKI-REVOKED"), quick="A", detail="B", source_refs=refs))
        check("revoked-source-draft-not-created", not (vault / "inbox/revoked.md").exists())
    output = dict(fixture=str(BASE), checks=checks, failed=sum(not c["passed"] for c in checks),
        scope="Actual public BM CLI/MCP and synthetic KCE Wiki/draft provenance only; not full A05, authenticated Harness or Token/quality acceptance.")
    (ROOT / "docs/evidence/KCE-008-live.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(bool(output["failed"]))


if __name__ == "__main__":
    asyncio.run(main())
