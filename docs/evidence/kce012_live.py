"""受控 stdio 真实 BM/SDK 合成接入；保留原始回执，不覆盖历史。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import yaml
from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.publication.authority import PublicationAuthority
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import capability_snapshot
from kce_core.harness import TOOL_SCHEMAS


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")


async def main():
    output = ROOT / "docs/evidence" / (sys.argv[1] if len(sys.argv) > 1 else "KCE-012-live.json")
    assert output.parent == ROOT / "docs/evidence" and not output.exists()
    base = ROOT / "runtime/kce012" / datetime.now(timezone.utc).strftime("live-%Y%m%dT%H%M%S")
    for name in ("vault/inbox", "vault/wiki", "runtime", "capabilities/synthetic", "consumer"):
        (base / name).mkdir(parents=True)
    deployment = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
    deployment.update(domain_id="synthetic-harness", knowledge_root="vault", capability_root="capabilities", runtime_root="runtime")
    deployment["network"]["allowed_model_providers"] = ["openai"]
    (base / "deployment.yaml").write_text(yaml.safe_dump(deployment), encoding="utf-8")
    skill = base / "capabilities/synthetic/SKILL.md"
    skill.write_bytes(b"---\nname: synthetic\nversion: '0.1.0'\ndescription: Synthetic only\n---\nKCE012_CAPABILITY_PROOF. Recommendation only; never execute.\n")
    manifest = dict(id="skill.synthetic", name="synthetic", version="0.1.0", kind="skill", domain="demo",
        status="stable", description="Local synthetic test only", triggers=["harnessproof"], inputs=["fixture"], outputs=["report"],
        knowledge_refs=[], required_dependencies=[], optional_dependencies=[], permissions=dict(filesystem="none", network=False, database="none"),
        cost=dict(instruction_tokens=100, estimated_tool_calls=0), compatibility=dict(codex="supported"),
        source_ref="local-authored-synthetic:kce012", license="MIT", resources={}, content_sha256=hashlib.sha256(skill.read_bytes()).hexdigest())
    (skill.parent / "capability.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    cap_policy = dict(domain_id="synthetic-harness", harness="codex", harness_version="0.171.0-alpha.13.2",
        permissions=manifest["permissions"], approved_capabilities={"skill.synthetic": "0.1.0"}, allowed_licenses=["MIT"],
        model_provider="openai", allowed_model_providers=["openai"], access_epoch=1)
    policy = dict(version=1, domain_id="synthetic-harness", harness="codex", harness_version=cap_policy["harness_version"],
        model_provider="openai", allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope="personal",
        capability_source_sha256=capability_snapshot(base / "capabilities"), capability_policy=cap_policy)
    save(base / "deployment.harness.json", policy)
    authority = PublicationAuthority.bootstrap(base / "vault", "synthetic-harness")
    backend = BasicMemoryCLI(base / "vault", base / "runtime/bm")
    metadata = dict(id="KB-HARNESS-SEED", title="Synthetic harness", type="concept", domain="engineering", topics=[], scope="personal",
        sensitivity="private", status="draft", confidence="supported", revision=1, created_at="2026-12-01", updated_at="2026-12-01",
        summary="Synthetic only", sources=["SRC-SYNTHETIC"], related=[], project_refs=[], embed=False)
    raw = "---\n" + yaml.safe_dump(metadata) + "---\n\n## Quick Knowledge\nharnessprobe KCE012_READ_PROOF\n\n## Detailed Wiki\nSynthetic controlled data.\n\n## Evidence\nSRC-SYNTHETIC"
    (base / "vault/inbox/seed.md").write_bytes(raw.encode())
    candidate = await asyncio.to_thread(authority.prepare, "inbox/seed.md", "wiki/seed.md", normalizer=backend.normalize)
    approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
    command = dict(command=sys.executable, args=["-I", str(ROOT / "scripts/kce-mcp.py"), "--config", str(base / "deployment.yaml")])
    records, checks = [], []
    async with Client(StdioServerParameters(**command, env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")),
                      mode="legacy", read_timeout_seconds=120) as client:
        tools = await client.list_tools()
        names = [tool.name for tool in tools.tools] if hasattr(tools, "tools") else [tool.name for tool in tools]
        checks.append(dict(name="six-tools-no-review-or-execute", passed=set(names) == set(TOOL_SCHEMAS)))
        async def call(name, args, expected=None):
            result = await client.call_tool(name, args)
            payload = result.structured_content
            if not isinstance(payload, dict):
                payload = json.loads("".join(block.text for block in result.content if block.type == "text"))
            records.append(dict(tool=name, result=payload, is_error=result.is_error))
            checks.append(dict(name=name + "-" + str(len(records)), passed=(payload["ok"] if expected is None else
                not payload["ok"] and payload["error"]["code"] == expected) and result.is_error == (not payload["ok"])))
            return payload
        await call("publish", {}, "UNSUPPORTED")
        await call("kb_read", dict(id=approved["id"], reviewer="forged"), "INVALID_ARGUMENT")
        await call("kb_read", dict(id=approved["id"], revision=2), "CONFLICT")
        read = await call("kb_read", dict(id=approved["id"], revision=1))
        checks.append(dict(name="actual-bm-approved-fields", passed=read.get("data", {}).get("content") == "harnessprobe KCE012_READ_PROOF"
            and read["data"]["sources"] == ["SRC-SYNTHETIC"] and read["data"]["checksum"] == approved["checksum"]))
        search = await call("kb_search", dict(query="harnessprobe"))
        checks.append(dict(name="actual-router-hit", passed=len(search.get("data", {}).get("hits", [])) == 1))
        draft = "---\n" + yaml.safe_dump(metadata | {"id": "KB-HARNESS-NEW"}) + "---\n\nSynthetic MCP draft."
        captured = await call("kb_capture", dict(content=draft))
        checks.append(dict(name="actual-stdin-write-draft", passed=captured.get("data", {}).get("state") == "persisted"
            and captured["data"]["status"] == "draft" and authority.lookup("KB-HARNESS-NEW") is None))
        await call("kb_read", dict(id="KB-HARNESS-NEW"), "FORBIDDEN")
        await call("cap_discover", dict(task="harnessproof"))
        plan = await call("cap_compose", dict(task="harnessproof", requested_mode="native_lazy",
            budget=dict(max_skills=3, max_tools=3, context_units=16000, max_calls=8)))
        checks.append(dict(name="recommendation-only", passed=plan.get("data", {}).get("mode") == "recommendation_only"))
        if plan.get("data", {}).get("plan_id"):
            description = await call("cap_describe", dict(plan_id=plan["data"]["plan_id"], capability_id="skill.synthetic", version="0.1.0"))
            checks.append(dict(name="cap-body-proof", passed="KCE012_CAPABILITY_PROOF" in str(description.get("data"))))
        authority.revoke(approved["id"], expected_revision=1)
        await call("kb_read", dict(id=approved["id"]), "FORBIDDEN")
        revoked = await call("kb_search", dict(query="harnessprobe"))
        checks.append(dict(name="revoked-search-empty", passed=revoked.get("data", {}).get("hits") == []))
    # 生成另一个新已审资产供真实 Codex 和 DSH 客户端跨读；旧撤回绝不复活。
    (base / "vault/inbox/model.md").write_bytes(raw.replace("KB-HARNESS-SEED", "KB-HARNESS-MODEL").encode())
    candidate = await asyncio.to_thread(authority.prepare, "inbox/model.md", "wiki/model.md", normalizer=backend.normalize)
    model_asset = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
    record = dict(fixture=str(base), approved=approved, model_asset=model_asset, transport=command, checks=checks,
        records=records, failed=sum(not check["passed"] for check in checks),
        scope="Real BM 1.0.0 CLI + MCP SDK 2.3.0 controlled stdio synthetic fixture; no model, deployment isolation or A12 certification")
    save(output, record)
    print(json.dumps(dict(fixture=str(base), failed=record["failed"], checks=len(checks))))
    assert record["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
