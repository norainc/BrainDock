"""全新合成根实测恢复、撤权、BM公开重建和离线本地读；不执行Git写。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.reconciliation import reconcile
from kce_core.recovery import create_snapshot, restore_snapshot


async def main():
    output = ROOT / "docs/evidence" / sys.argv[1]
    assert output.parent == ROOT / "docs/evidence" and not output.exists()
    base = ROOT / "runtime/kce013" / datetime.now(timezone.utc).strftime("live-%Y%m%dT%H%M%S")
    for name in ("vault/inbox", "vault/wiki", "capabilities", "runtime"):
        (base / name).mkdir(parents=True)
    vault, runtime = base / "vault", base / "runtime"
    domain = "synthetic-recovery"
    authority = PublicationAuthority.bootstrap(vault, domain)
    backend = BasicMemoryCLI(vault, runtime / "bm")
    metadata = dict(id="KB-RECOVERY-DRAFT", title="Synthetic recovery", type="concept", domain="engineering", topics=[],
        scope="personal", sensitivity="private", status="draft", confidence="supported", revision=1,
        created_at="2026-12-01", updated_at="2026-12-01", summary="Synthetic only", sources=["SRC-SYNTHETIC"],
        related=[], project_refs=[], embed=False)
    raw = "---\n" + yaml.safe_dump(metadata) + "---\n\n## Quick Knowledge\nrecoveryprobe SYNTHETIC_RECOVERY_PROOF\n\n## Evidence\nSRC-SYNTHETIC"
    (vault / "inbox/draft.md").write_bytes(raw.encode())
    candidate = await asyncio.to_thread(authority.prepare, "inbox/draft.md", "wiki/note.md", normalizer=backend.normalize)
    approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
    adapter = KnowledgeAdapter(vault, domain, backend, authority.lookup)
    checks = {}
    checks["approved-original-real-bm"] = (await adapter.read(approved["id"]))["checksum"] == approved["checksum"]
    events = EventStore(runtime, domain, create=True)
    events.append(dict(event_id="evt-recovery001", request_id="req-recovery001", domain=domain,
        harness="kce", event_type="knowledge.read", asset_kind="knowledge", asset_id=approved["id"], revision="1",
        occurred_at=datetime.now(timezone.utc).isoformat(), evidence_kind="observed", result_code="ok"))
    (base / "capabilities/SKILL.md").write_bytes(b"---\nname: synthetic-recovery\n---\nSynthetic inert recovery fixture.\n")
    stamp = time.time()
    snapshot = create_snapshot(events, "snapshots/recovery", knowledge_root=vault, capability_root=base / "capabilities",
                               knowledge_files=["wiki/note.md"], capability_files=["SKILL.md"])
    authority.revoke(approved["id"], expected_revision=1)
    revoked_state = (vault / ".knowledge/publications.json").read_bytes()
    try:
        await adapter.read(approved["id"])
    except KCEError as error:
        checks["original-revoked-before-restore"] = error.code == "FORBIDDEN"
    else:
        checks["original-revoked-before-restore"] = False
    restore_started = time.monotonic()
    age_at_restore = time.time() - stamp
    recovered = restore_snapshot(runtime / "snapshots/recovery", base / "restored", domain_id=domain,
                                 manifest_sha256=snapshot["manifest_sha256"])
    restored = base / "restored"
    checks["event-row-backup-restore"] = recovered["event_count"] == 1 and recovered["event_integrity"] == "ok"
    checks["no-approval-installed"] = not (restored / "knowledge/.knowledge").exists()
    try:
        PublicationAuthority(restored / "knowledge", domain)
    except KCEError as error:
        checks["restored-read-unavailable-without-reapproval"] = error.code == "UNAVAILABLE"
    else:
        checks["restored-read-unavailable-without-reapproval"] = False
    checks["original-revocation-unchanged"] = (vault / ".knowledge/publications.json").read_bytes() == revoked_state
    restored_backend = BasicMemoryCLI(restored / "knowledge", restored / "bm-runtime")
    before = (restored / "knowledge/wiki/note.md").read_bytes()
    # 全新BM profile意味着不存在旧索引；仅调用固定版本的官方project index。
    indexed = await reconcile(restored / "knowledge", restored_backend.index)
    rebuilt = await restored_backend.read("wiki/note.md")
    checks["fresh-index-rebuild-source-identical"] = (indexed["state"] == "indexed"
        and (restored / "knowledge/wiki/note.md").read_bytes() == before
        and rebuilt["content"].encode() == before)
    rebuild_elapsed = time.monotonic() - restore_started
    # 本地可信夹具显式开启新批准权威并独立复审为新资产，不恢复旧记录/ID。
    restored_authority = PublicationAuthority.bootstrap(restored / "knowledge", domain)
    checks["old-id-remains-unapproved"] = restored_authority.lookup(approved["id"]) is None
    (restored / "knowledge/inbox").mkdir()
    (restored / "knowledge/inbox/review.md").write_bytes(raw.encode())
    reviewed = await asyncio.to_thread(restored_authority.prepare, "inbox/review.md", "wiki/reviewed.md", normalizer=restored_backend.normalize)
    fresh = await restored_authority.approve(reviewed["candidate_id"], reviewed["sha256"], indexer=restored_backend.index, backend=restored_backend)
    fresh_adapter = KnowledgeAdapter(restored / "knowledge", domain, restored_backend, restored_authority.lookup)
    class Unavailable:
        async def read(self, relative):
            raise KCEError("UNAVAILABLE", "synthetic index unavailable")
    unavailable = KnowledgeAdapter(restored / "knowledge", domain, Unavailable(), restored_authority.lookup)
    try:
        await unavailable.read(fresh["id"])
    except KCEError as error:
        checks["index-unavailable-fails-closed"] = error.code == "UNAVAILABLE"
    else:
        checks["index-unavailable-fails-closed"] = False
    # 无Git命令/远端/网络凭据，BM固定本地模式；不声称OS网络出口认证。
    prior = os.environ.get("PATH")
    os.environ["PATH"] = ""
    try:
        offline = await fresh_adapter.read(fresh["id"])
        checks["local-read-without-git-command"] = "SYNTHETIC_RECOVERY_PROOF" in str(offline)
        restored_authority.revoke(fresh["id"], expected_revision=1)
        try:
            await fresh_adapter.read(fresh["id"])
        except KCEError as error:
            checks["offline-revocation-fails-closed"] = error.code == "FORBIDDEN"
        else:
            checks["offline-revocation-fails-closed"] = False
    finally:
        if prior is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = prior
    # 已撤回优先拒绝；另一个活跃原权威是独立恢复根，不能复用旧批准。
    checks["receipt-preserved-exactly"] = (restored / "audit/.knowledge/publications.json").read_bytes() == (runtime / "snapshots/recovery/knowledge/.knowledge/publications.json").read_bytes()
    result = dict(fixture=str(base), checks=checks, failed=sum(not value for value in checks.values()),
        snapshot=snapshot, recovery=recovered, restore_and_fresh_index_seconds=rebuild_elapsed,
        snapshot_age_at_restore_seconds=age_at_restore,
        scope="one synthetic note, one inert skill, one event; plaintext staging; no Git writes, encryption, full RTO/RPO, multi-device ACL or network egress certification",
        source_sha256=hashlib.sha256(before).hexdigest(), original_asset=approved["id"], newly_reviewed_asset=fresh["id"])
    with output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps(dict(failed=result["failed"], checks=len(checks), fixture=str(base), rebuild_seconds=rebuild_elapsed)))
    assert result["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
