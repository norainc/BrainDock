"""KCE-009 实际发布批准 + 固定 BM CLI/MCP 搜索；仅合成材料。"""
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
from kce_core.knowledge import KnowledgeAdapter
from kce_core.publication.authority import PublicationAuthority
from kce_core.wiki import WikiService
from kce_core.router import KnowledgeRouter
from kce_core.errors import KCEError
from g0_linux_chain import container_args
from g0_run import ENV

BASE = ROOT / "runtime/kce009" / datetime.now(timezone.utc).strftime("live-%Y%m%dT%H%M%S")


async def main():
    vault = BASE / "vault"
    for path in (vault / "inbox", vault / "wiki", BASE / "runtime"):
        path.mkdir(parents=True)
    authority = PublicationAuthority.bootstrap(vault, "synthetic-router")
    public = BasicMemoryCLI(vault, BASE / "runtime/bm")
    metadata = dict(id="KB-ROUTER-SEED", title="Synthetic router", type="concept", domain="engineering",
        topics=[], scope="personal", sensitivity="private", status="draft", confidence="supported", revision=1,
        created_at="2026-12-01", updated_at="2026-12-01", summary="Synthetic only", sources=["SRC-SYNTHETIC"],
        related=[], project_refs=[], embed=False)
    content = "---\n" + yaml.safe_dump(metadata) + "---\n\n## Quick Knowledge\nrouterprobe safe\n\n## Detailed Wiki\nrouterprobe details\n\n## Evidence\nSRC-SYNTHETIC"
    (vault / "inbox/seed.md").write_bytes(content.encode())
    candidate = await asyncio.to_thread(authority.prepare, "inbox/seed.md", "wiki/seed.md", normalizer=public.normalize)
    approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=public.index, backend=public)
    before = hashlib.sha256((vault / "wiki/seed.md").read_bytes()).hexdigest()
    cli_result = await public.search("routerprobe")
    checks = [dict(name="actual-cli-search-path-contract", passed="wiki/seed.md" in cli_result["paths"])]
    args = container_args(dict(fixture=str(BASE)))
    args[-1:-1] = ["--env", "HOME=/state/home", "--env", "USERPROFILE=/state/home", "--mount",
        f"type=bind,src={ROOT / 'docs/evidence/g0_bm_container_start.py'},dst=/driver.py,readonly"]
    args += ["python", "/driver.py"]
    async with Client(StdioServerParameters(command="docker", args=args, env=ENV), mode="legacy", read_timeout_seconds=90) as client:
        backend = BasicMemoryMCP(client, project="main", timeout=45)
        adapter = KnowledgeAdapter(vault, "synthetic-router", backend, authority.lookup)
        router = KnowledgeRouter(WikiService(adapter))
        result = await router.search("routerprobe")
        checks.append(dict(name="actual-mcp-search-approved-quick", passed=len(result["hits"]) == 1 and
            result["hits"][0]["id"] == approved["id"] and result["hits"][0]["content"] == "routerprobe safe"))
        no_answer = await router.search("absentuniquesynthetic")
        checks.append(dict(name="actual-no-answer", passed=no_answer["hits"] == [] and no_answer["reason"] == "no_match"))
        budget = await router.search("routerprobe", budget_tokens=1)
        checks.append(dict(name="actual-budget-refused", passed=budget["hits"] == [] and budget["reason"] == "budget_exceeded"))
        authority.revoke(approved["id"], expected_revision=1)
        revoked = await router.search("routerprobe")
        checks.append(dict(name="actual-index-still-has-revoked-but-router-denies", passed=revoked["hits"] == [] and
            "wiki/seed.md" in (await backend.search("routerprobe"))["paths"]))
        try:
            await router.read(approved["id"])
        except KCEError as error:
            checks.append(dict(name="actual-revoked-read-denied", passed=error.code == "FORBIDDEN"))
        else:
            checks.append(dict(name="actual-revoked-read-denied", passed=False))
    checks.append(dict(name="formal-bytes-unchanged", passed=before == hashlib.sha256((vault / "wiki/seed.md").read_bytes()).hexdigest()))
    output = dict(fixture=str(BASE), checks=checks, failed=sum(not check["passed"] for check in checks),
        scope="Actual synthetic PublicationAuthority + Windows BM CLI + fixed offline Linux BM MCP, no model or deployed Harness")
    (ROOT / "docs/evidence/KCE-009-live.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, indent=2))
    assert output["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
