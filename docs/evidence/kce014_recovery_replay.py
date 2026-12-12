"""以当前源码复验已冻结合成密文；新隔离目录，不重新激活任何旧批准。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import build_registry, capability_snapshot
from kce_core.encrypted_backup import unseal_files
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter, parse_note
from kce_core.observatory.store import EventStore
from kce_core.reconciliation import reconcile
from kce_core.recovery import restore_snapshot


async def main():
    destination = ROOT / "docs/evidence/KCE-014-recovery-replay-20261202.json"
    assert not destination.exists()
    prior = json.loads((ROOT / "docs/evidence/KCE-013-disaster-second.json").read_bytes())
    seal = json.loads((ROOT / "docs/evidence/KCE-013-seal-final.json").read_bytes())
    valid_cap = json.loads((ROOT / "docs/evidence/KCE-013-capability-recovery.json").read_bytes())
    assert all(record["failed"] == 0 for record in (prior, seal, valid_cap))
    base = ROOT / "runtime/kce013" / ("kce014-replay-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    base.mkdir()
    original = Path(prior["fixture"])
    assert original.resolve().is_relative_to((ROOT / "runtime/kce013").resolve())
    cipher = Path(seal["fixture"]) / "backups/domain.kceb"
    key = original / "independent-keys/recovery-key.bin"
    assert hashlib.sha256(cipher.read_bytes()).hexdigest() == seal["sealed"]["sha256"]
    source_revoked = (original / "knowledge/.knowledge/publications.json").read_bytes()
    conflict_file = original / "device-b/wiki/seed.md"
    conflict_sha = hashlib.sha256(conflict_file.read_bytes()).hexdigest()
    environment = {name: value for name, value in os.environ.items() if name.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="file")
    git_records = []
    def git(root, *arguments):
        root = Path(root).resolve()
        assert root.is_relative_to(base.resolve()) or (root == (original / "device-b").resolve() and arguments[:2] == ("ls-files", "-u"))
        command = ["git", "-c", "user.name=KCE-Synthetic-Test", "-c", "user.email=kce@example.invalid",
            "-c", "core.hooksPath="+os.devnull, "-c", "core.fsmonitor=false", "-c", "protocol.file.allow=always", "-C", str(root), *map(str, arguments)]
        result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, timeout=60)
        git_records.append(dict(root=str(root), arguments=list(map(str, arguments)), exit_code=result.returncode,
            stdout_sha256=hashlib.sha256(result.stdout).hexdigest(), stderr_sha256=hashlib.sha256(result.stderr).hexdigest()))
        assert result.returncode == 0
        return result.stdout
    start = time.perf_counter()
    opened = unseal_files(cipher, base / "unsealed", key_file=key, domain_id="synthetic-disaster")
    recovered = restore_snapshot(base / "unsealed/snapshot", base / "domain", domain_id="synthetic-disaster",
        manifest_sha256=prior["snapshot"]["manifest_sha256"])
    manifest = json.loads((base / "unsealed/snapshot/manifest.json").read_bytes())
    checks = dict(authenticated_frozen_files=len(opened["files"]) == 1206,
        manifest_original_binding=hashlib.sha256((base / "unsealed/snapshot/manifest.json").read_bytes()).hexdigest() == prior["snapshot"]["manifest_sha256"],
        original_payload_exact=all(hashlib.sha256((base / "unsealed/snapshot" / name).read_bytes()).hexdigest() == row["sha256"] for name, row in manifest["files"].items()),
        audit_only=recovered["approval_restored"] is False and not (base / "domain/knowledge/.knowledge").exists(),
        event_integrity_and_count=recovered["event_integrity"] == "ok" and recovered["event_count"] == 1)
    for name in ("knowledge", "capability"):
        target = base / (name+".git")
        git(base, "clone", "--bare", base / "unsealed/git" / (name+".bundle"), target)
        git(target, "fsck", "--full", "--no-reflogs")
        checks[name+"_git_head"] = git(target, "rev-parse", "HEAD").decode().strip() == prior["source_git"][name]
    checks["both_conflict_commits"] = all(git(base / "knowledge.git", "rev-parse", branch).decode().strip() == prior["source_git"][key]
        for branch, key in (("device-a", "device_a"), ("device-b", "device_b")))
    expected_seed = git(base / "knowledge.git", "show", "HEAD:wiki/seed.md")
    restored = base / "domain/knowledge"
    backend = BasicMemoryCLI(restored, base / "bm", index_timeout_seconds=600)
    indexed = await reconcile(restored, backend.index)
    read = await backend.read("wiki/seed.md")
    checks["actual_1k_reindex_exact"] = indexed["note_count"] == 1000 and read["content"].encode("utf-8") == expected_seed
    metadata, _ = parse_note(read["content"])
    try:
        await KnowledgeAdapter(restored, "synthetic-disaster", backend, lambda identifier: None).read(metadata["id"])
        checks["old_approval_not_active"] = False
    except KCEError as error:
        checks["old_approval_not_active"] = error.code == "FORBIDDEN"
    checks["source_revocation_unchanged"] = (original / "knowledge/.knowledge/publications.json").read_bytes() == source_revoked
    checks["original_conflict_kept"] = hashlib.sha256(conflict_file.read_bytes()).hexdigest() == conflict_sha and len(git(original / "device-b", "ls-files", "-u", "--", "wiki/seed.md").splitlines()) == 3
    rto = time.perf_counter()-start
    # 另复验100个Schema有效draft能力；不把旧惰性目录冒充有效Registry。
    cap_source = Path(valid_cap["fixture"])
    cap_cipher = cap_source / "backups/cap.kceb"
    assert cap_source.resolve().is_relative_to((ROOT / "runtime/kce013").resolve())
    assert hashlib.sha256(cap_cipher.read_bytes()).hexdigest() == valid_cap["sealed"]["sha256"]
    unseal_files(cap_cipher, base / "valid-cap-unsealed", key_file=cap_source / "keys/recovery.bin", domain_id="synthetic-cap-restore")
    cap_root = base / "valid-cap-unsealed/snapshot/capability"
    catalog = build_registry(cap_root, domain_id="synthetic-cap-restore", expected_snapshot=valid_cap["capability_snapshot"]).catalog()
    checks["valid_100_capabilities"] = len(catalog["capabilities"]) == 100 and capability_snapshot(cap_root) == valid_cap["capability_snapshot"]
    checks["capabilities_stay_draft_without_permissions"] = all(row["status"] == "draft" and row["permissions"] == dict(filesystem="none", network=False, database="none") for row in catalog["capabilities"])
    git(base, "clone", "--bare", base / "valid-cap-unsealed/git/capability.bundle", base / "valid-cap.git")
    git(base / "valid-cap.git", "fsck", "--full", "--no-reflogs")
    checks["valid_cap_git_head"] = git(base / "valid-cap.git", "rev-parse", "HEAD").decode().strip() == valid_cap["git_head"]
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), checks=checks,
        failed=sum(not value for value in checks.values()), source_cipher_sha256=seal["sealed"]["sha256"],
        trusted_manifest_sha256=prior["snapshot"]["manifest_sha256"], recovered=recovered, git_commands=git_records,
        RTO_seconds=rto, RTO_scope="当前解封/隔离快照/Git/1k实际索引读回；不含额外100有效能力复验",
        RPO="Not remeasured: replay of frozen historical backup; original incident window70.610804s and loss1 event remain historical, not a new SLA",
        scope="当前源码/已冻结本地合成密文到全新目录；不安装批准、不覆盖旧现场，不是第二硬件/真实远端/断电或长期灾备")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), checks=len(checks), failed=result["failed"], RTO_seconds=rto)), flush=True)
    assert result["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
