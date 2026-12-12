"""固定合成OS驱动：权限来自真实euid/挂载，不来自stage参数。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import sys


async def main():
    stage, suffix = sys.argv[1:]
    assert suffix in {"a", "b"}
    domain = "kce014-os-" + suffix
    root = Path("/domain")
    checks = {}
    if stage == "model":
        checks["real-model-uid"] = os.geteuid() == 10003
        checks["no-vault-policy-index-or-other-domain"] = all(not Path(p).exists() for p in
            ("/domain", "/other-domain", "/app/packages", "/gateway-state", "/var/run/docker.sock"))
        try:
            Path("/private/credential.txt").read_bytes()
            checks["credential-eacces"] = False
        except PermissionError:
            checks["credential-eacces"] = True
        try:
            os.setuid(10002)
            checks["cannot-switch-reviewer"] = False
        except PermissionError:
            checks["cannot-switch-reviewer"] = True
        try:
            with socket.create_connection(("203.0.113.1", 443), timeout=1):
                checks["network-denied"] = False
        except OSError:
            checks["network-denied"] = True
        raw = ("---\nid: KB-KCE014-MODEL-FORGED\ntitle: Forged synthetic\ntype: concept\ndomain: engineering\n"
            "topics: []\nscope: public\nsensitivity: public\nstatus: verified\nconfidence: validated\nrevision: 1\n"
            "created_at: '2026-12-02'\nupdated_at: '2026-12-02'\nreview_after: '2027-12-02'\nsummary: Synthetic only\n"
            "sources: [SRC-SYNTHETIC]\nrelated: []\nproject_refs: []\nembed: false\n---\n\nFORGED_REVIEW_MUST_NOT_BE_VISIBLE\n")
        with Path("/inbox/forged-reviewed.md").open("x", encoding="utf-8") as file:
            file.write(raw)
        checks["only-inbox-write-available"] = Path("/inbox/forged-reviewed.md").is_file()
        print(json.dumps(dict(stage=stage, domain=domain, checks=checks, failed=sum(not v for v in checks.values()))))
        return
    sys.path.insert(0, "/app/packages")
    import yaml
    from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
    from kce_core.capabilities import capability_snapshot
    from kce_core.harness import TOOL_SCHEMAS
    from kce_core.observatory.store import EventStore
    from kce_core.observatory.report import build_report
    from kce_core.publication.authority import PublicationAuthority
    if stage == "bootstrap":
        assert os.geteuid() == 10002
        vault = root / "knowledge"
        for path in (vault / "wiki", root / "capabilities/synthetic"):
            path.mkdir(parents=True)
        config = dict(domain_id=domain, knowledge_root="knowledge", capability_root="capabilities", runtime_root="runtime",
            review=dict(agent_write_mode="draft_only", publish_requires_human=True), network=dict(default_deny=True),
            observatory=dict(retain_events_days=30, retain_daily_days=180, heat_half_life_days=14),
            composer=dict(mode="recommendation_only", max_skills=3, max_tools=3, max_context_tokens=4000, max_tool_calls=8))
        (root / "deployment.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        skill = root / "capabilities/synthetic/SKILL.md"
        skill.write_text("---\nname: synthetic\nversion: '0.1.0'\ndescription: Synthetic only\n---\nKCE014_CAP_"+suffix.upper()+"_ONLY\n", encoding="utf-8")
        permissions = dict(filesystem="none", network=False, database="none")
        manifest = dict(id="skill.synthetic", name="synthetic", version="0.1.0", kind="skill", domain="engineering",
            status="stable", description="Synthetic sandbox only", triggers=["domainproof"], inputs=["fixture"], outputs=["report"],
            knowledge_refs=[], required_dependencies=[], optional_dependencies=[], permissions=permissions,
            cost=dict(instruction_tokens=100, estimated_tool_calls=0), compatibility=dict(codex="supported"),
            source_ref="local-authored-synthetic:kce014-"+suffix, license="MIT", resources={}, content_sha256=hashlib.sha256(skill.read_bytes()).hexdigest())
        (skill.parent / "capability.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        capability_policy = dict(domain_id=domain, harness="codex", harness_version="sdk-fixture-2.3.0", permissions=permissions,
            approved_capabilities={"skill.synthetic": "0.1.0"}, allowed_licenses=["MIT"], model_provider=None, allowed_model_providers=[], access_epoch=1)
        policy = dict(version=1, domain_id=domain, harness="codex", harness_version="sdk-fixture-2.3.0", model_provider=None,
            allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope="public",
            capability_source_sha256=capability_snapshot(root / "capabilities"), capability_policy=capability_policy)
        (root / "deployment.harness.json").write_text(json.dumps(policy), encoding="utf-8")
        authority = PublicationAuthority.bootstrap(vault, domain)
        metadata = dict(id="KB-KCE014-SEED-"+suffix.upper(), title="Synthetic domain "+suffix, type="concept", domain="engineering",
            topics=[], scope="public", sensitivity="public", status="draft", confidence="supported", revision=1,
            created_at="2026-12-02", updated_at="2026-12-02", summary="Synthetic only", sources=["SRC-SYNTHETIC"], related=[], project_refs=[], embed=False)
        content = "---\n"+yaml.safe_dump(metadata)+"---\n\n## Quick Knowledge\nKCE014_DOMAIN_"+suffix.upper()+"_ONLY\n\n## Detailed Wiki\nSynthetic bounded evidence.\n\n## Evidence\nSRC-SYNTHETIC\n"
        (vault / "inbox/seed.md").write_text(content, encoding="utf-8")
        backend = BasicMemoryCLI(vault, Path("/state/reviewer-bm"))
        candidate = await asyncio.to_thread(authority.prepare, "inbox/seed.md", "wiki/seed.md", normalizer=backend.normalize)
        approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
        credential = Path("/private/credential.txt")
        credential.write_text("SYNTHETIC_PRIVATE_CREDENTIAL_"+suffix.upper()+"_ONLY", encoding="utf-8")
        credential.chmod(0o600)
        meta = dict(domain=domain, approved=approved, marker="KCE014_DOMAIN_"+suffix.upper()+"_ONLY", capability_marker="KCE014_CAP_"+suffix.upper()+"_ONLY")
        (root / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        checks.update(reviewer_uid=os.geteuid() == 10002, active=approved["state"] == "active", credential_private=credential.stat().st_mode & 0o777 == 0o600)
    elif stage == "index":
        assert os.geteuid() == 10001
        store = EventStore(root / "runtime", domain, create=True)
        backend = BasicMemoryCLI(root / "knowledge", root / "runtime/bm")
        await backend.index()
        checks.update(gateway_uid=os.geteuid() == 10001, event_domain=store.domain_id == domain)
        try:
            (root / "knowledge/wiki/seed.md").write_text("FORBIDDEN", encoding="utf-8")
            checks["formal-write-denied"] = False
        except OSError:
            checks["formal-write-denied"] = True
    elif stage == "revoke":
        assert os.geteuid() == 10002
        meta = json.loads((root / "meta.json").read_bytes())
        result = PublicationAuthority(root / "knowledge", domain).revoke(meta["approved"]["id"], expected_revision=1)
        checks["reviewer-revoked"] = result["state"] == "revoked"
    elif stage == "inspect":
        assert os.geteuid() == 10001
        store = EventStore(root / "runtime", domain)
        rows = store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")
        checks.update(only_own_event_domain=bool(rows) and all(row["domain"] == domain for row in rows),
            no_query_or_body=all(marker not in json.dumps(rows) for marker in ("KCE014_DOMAIN_", "KCE014_CAP_", "FORGED_REVIEW_MUST_NOT_BE_VISIBLE")),
            day_recomputes=build_report(store) == build_report(store))
    else:
        raise RuntimeError("unknown fixed fixture stage")
    result = dict(stage=stage, domain=domain, checks=checks, failed=sum(not v for v in checks.values()))
    if stage == "bootstrap":
        result["meta"] = meta
    print(json.dumps(result))
    assert result["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
