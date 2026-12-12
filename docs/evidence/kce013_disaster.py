"""新合成本地Git双设备冲突、1k笔记密文灾备；不改根项目Git或真实库。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import yaml
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.encrypted_backup import seal_files, unseal_files
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.reconciliation import require_clean_git, reconcile
from kce_core.recovery import create_snapshot, restore_snapshot


async def main():
    output = ROOT / "docs/evidence" / sys.argv[1]
    assert output.parent == ROOT / "docs/evidence" and not output.exists()
    base = ROOT / "runtime/kce013" / datetime.now(timezone.utc).strftime("disaster-%Y%m%dT%H%M%S")
    for name in ("knowledge/wiki", "knowledge/inbox", "capability", "runtime", "artifacts", "backups", "independent-keys", "restore"):
        (base / name).mkdir(parents=True)
    logs, checks = [], {}
    env = {k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    def git(root, *args, expected=0):
        root = Path(root).resolve()
        assert root.is_relative_to(base.resolve())
        command = ["git", "-c", "user.name=KCE-Synthetic-Test", "-c", "user.email=kce@example.invalid",
            "-c", "core.autocrlf=false", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
            "-c", "protocol.file.allow=always", "-C", str(root), *map(str,args)]
        r = subprocess.run(command, capture_output=True, env=env, timeout=60)
        # 不记录正文、密钥或完整命令输出；只保存合成命令结果及输出hash。
        logs.append(dict(args=list(map(str,args)), root=str(root), exit_code=r.returncode,
                         stdout_sha256=hashlib.sha256(r.stdout).hexdigest(), stderr_sha256=hashlib.sha256(r.stderr).hexdigest()))
        assert (r.returncode == expected if expected is not None else r.returncode != 0), (args,r.returncode,r.stderr[-500:])
        return r.stdout
    vault, cap, runtime = base / "knowledge", base / "capability", base / "runtime"
    domain = "synthetic-disaster"
    authority = PublicationAuthority.bootstrap(vault, domain)
    backend = BasicMemoryCLI(vault, runtime / "bm")
    meta = dict(id="KB-DISASTER-DRAFT", title="Synthetic disaster", type="concept", domain="engineering", topics=[], scope="personal",
        sensitivity="private", status="draft", confidence="supported", revision=1, created_at="2026-12-01", updated_at="2026-12-01",
        summary="Synthetic disaster only", sources=["SRC-SYNTHETIC"], related=[], project_refs=[], embed=False)
    def document(metadata, body):
        return ("---\n" + yaml.safe_dump(metadata) + "---\n\n## Quick Knowledge\n" + body + "\n\n## Evidence\nSRC-SYNTHETIC").encode()
    (vault / "inbox/seed.md").write_bytes(document(meta, "DISASTER_APPROVED_PROOF"))
    # 999个未批准的合成draft用于真实索引恢复规模，不冒充1000条已审批知识。
    for i in range(999):
        (vault / f"wiki/filler-{i:04}.md").write_bytes(document(meta | {"id":f"KB-FILLER-{i:04}","title":f"Synthetic filler {i:04}"}, f"synthetic filler {i:04}"))
    candidate = await asyncio.to_thread(authority.prepare, "inbox/seed.md", "wiki/seed.md", normalizer=backend.normalize)
    approved = await authority.approve(candidate["candidate_id"],candidate["sha256"],indexer=backend.index,backend=backend)
    original_raw = (vault / "wiki/seed.md").read_bytes()
    checks["source-real-approved-read"] = (await KnowledgeAdapter(vault,domain,backend,authority.lookup).read(approved["id"]))["checksum"] == approved["checksum"]
    for i in range(100):
        directory=cap/f"synthetic-{i:03}"; directory.mkdir()
        skill=b"---\nname: synthetic-disaster\n---\nSynthetic inert draft skill, never execute.\n"
        (directory/"SKILL.md").write_bytes(skill)
        (directory/"capability.yaml").write_text(yaml.safe_dump(dict(id=f"skill.disaster-{i:03}",version="0.1.0",kind="skill",status="draft",
            content_sha256=hashlib.sha256(skill).hexdigest())),encoding="utf-8")
    for root in (vault,cap):
        (root/".gitattributes").write_bytes(b"*.md text eol=lf\n")
        git(root,"init","--initial-branch=main")
    (vault/".gitignore").write_bytes(b"inbox/\n")
    knowledge_files=[p.relative_to(vault).as_posix() for p in sorted((vault/"wiki").glob("*.md"))]
    cap_files=[p.relative_to(cap).as_posix() for p in sorted(cap.rglob("*")) if p.suffix in {".md",".yaml"}]
    git(vault,"add","--",".gitattributes",".gitignore",".knowledge/publications.json",".knowledge/review-policy.json",*knowledge_files)
    git(vault,"commit","-m","Synthetic reviewed baseline and unapproved scale fixtures")
    git(cap,"add","--",".gitattributes",*cap_files); git(cap,"commit","-m","Synthetic inert capability baseline")
    original_head=require_clean_git(vault); cap_head=require_clean_git(cap)
    git(base,"clone","--bare",vault,base/"local-remote.git")
    for device in ("device-a","device-b"):
        git(base,"clone",base/"local-remote.git",base/device)
    a,b=base/"device-a",base/"device-b"
    for root, marker in ((a,b"DEVICE_A_ONLY"),(b,b"DEVICE_B_ONLY")):
        (root/"wiki/seed.md").write_bytes(original_raw.replace(b"DISASTER_APPROVED_PROOF",marker))
        git(root,"add","--","wiki/seed.md");git(root,"commit","-m","Synthetic concurrent device edit")
    a_head=require_clean_git(a);b_head=require_clean_git(b)
    git(b,"fetch",a,"main")
    git(b,"merge","--no-edit","FETCH_HEAD",expected=1)
    conflict=(b/"wiki/seed.md").read_bytes()
    checks["real-unmerged-conflict-keeps-both"] = all(value in conflict for value in (b"DEVICE_A_ONLY",b"DEVICE_B_ONLY",b"<<<<<<<",b">>>>>>>"))
    checks["unmerged-stages-preserved"] = len(git(b,"ls-files","-u","--","wiki/seed.md").splitlines()) == 3
    try:
        require_clean_git(b)
    except KCEError as error:
        checks["conflict-guard-refuses"] = error.code=="CONFLICT"
    else:
        checks["conflict-guard-refuses"] = False
    called=False
    async def never_index():
        nonlocal called
        called=True
    try:
        await reconcile(b,never_index,require_git=True)
    except KCEError as error:
        checks["conflict-no-index-or-overwrite"] = error.code=="CONFLICT" and not called and (b/"wiki/seed.md").read_bytes()==conflict
    else:
        checks["conflict-no-index-or-overwrite"] = False
    changed_authority=PublicationAuthority(a,domain)
    try:
        await KnowledgeAdapter(a,domain,BasicMemoryCLI(a,runtime/"a-bm"),changed_authority.lookup).read(approved["id"])
    except KCEError as error:
        checks["changed-git-file-not-approved"] = error.code=="FORBIDDEN"
    else:
        checks["changed-git-file-not-approved"] = False
    # 把两个合成commit保存在bundle引用中；冲突工作树不resolve/reset/stash。
    git(vault,"fetch",a,"main:refs/heads/device-a");git(vault,"fetch",b,"main:refs/heads/device-b")
    git_bundles={}
    for name,root in (("knowledge",vault),("capability",cap)):
        bundle=base/"artifacts"/(name+".bundle")
        git(root,"bundle","create",bundle,"--all");git(root,"bundle","verify",bundle)
        git_bundles["git/"+name+".bundle"]=bundle
    bad=base/"artifacts/corrupted.bundle"
    raw=bytearray(git_bundles["git/knowledge.bundle"].read_bytes());raw[-1]^=1;bad.write_bytes(raw)
    git(base,"clone","--bare",bad,base/"bad-git-restore.git",expected=None)
    checks["corrupt-git-bundle-refused"] = True
    store=EventStore(runtime,domain,create=True)
    def event(number):
        return dict(event_id=f"evt-disaster{number:03}",request_id=f"req-disaster{number:03}",domain=domain,harness="kce",event_type="knowledge.read",
            asset_kind="knowledge",asset_id=approved["id"],revision="1",occurred_at=datetime.now(timezone.utc).isoformat(),evidence_kind="observed",result_code="ok")
    first=event(1);store.append(first)
    snapshot=create_snapshot(store,"snapshots/disaster",knowledge_root=vault,capability_root=cap,knowledge_files=knowledge_files,capability_files=cap_files)
    snapshot_root=runtime/"snapshots/disaster"
    files={"snapshot/"+p.relative_to(snapshot_root).as_posix():p for p in snapshot_root.rglob("*") if p.is_file()}|git_bundles
    key=base/"independent-keys/recovery-key.bin";key.write_bytes(AESGCM.generate_key(bit_length=256));key.chmod(0o600)
    ciphertext=base/"backups/domain.kceb"
    sealed=seal_files(files,ciphertext,key_file=key,domain_id=domain)
    checks["ciphertext-key-and-body-absent"] = key.read_bytes() not in ciphertext.read_bytes() and b"DISASTER_APPROVED_PROOF" not in ciphertext.read_bytes()
    # 备份之后出现的新事件与撤权：真实记录RPO丢失窗口，不能复活旧批准。
    store.append(event(2));authority.revoke(approved["id"],expected_revision=1)
    revoked=(vault/".knowledge/publications.json").read_bytes()
    incident=datetime.now(timezone.utc)
    start=time.monotonic()
    opened=unseal_files(ciphertext,base/"restore/unsealed",key_file=key,domain_id=domain)
    recovered=restore_snapshot(base/"restore/unsealed/snapshot",base/"restore/domain",domain_id=domain,manifest_sha256=snapshot["manifest_sha256"])
    for name,head in (("knowledge",original_head),("capability",cap_head)):
        dest=base/"restore"/(name+".git")
        git(base,"clone","--bare",base/"restore/unsealed/git"/(name+".bundle"),dest)
        git(dest,"fsck","--full","--no-reflogs")
        checks[name+"-git-head-restored"] = git(dest,"rev-parse","HEAD").decode().strip()==head
    restored_git=base/"restore/knowledge.git"
    checks["both-concurrent-commits-recoverable"] = (git(restored_git,"rev-parse","device-a").decode().strip()==a_head
        and git(restored_git,"rev-parse","device-b").decode().strip()==b_head)
    checks["git-blob-raw-canonical-hashes"] = git(restored_git,"show","HEAD:wiki/seed.md")==original_raw
    restored=base/"restore/domain/knowledge"
    new_backend=BasicMemoryCLI(restored,base/"restore/bm")
    indexed=await reconcile(restored,new_backend.index)
    read=await new_backend.read("wiki/seed.md")
    checks["1k-index-rebuilt-and-source-same"] = indexed["note_count"]==1000 and read["content"].encode()==original_raw
    checks["old-approval-not-installed"] = not (restored/".knowledge").exists()
    checks["original-revocation-not-rolled-back"] = (vault/".knowledge/publications.json").read_bytes()==revoked
    checks["event-point-and-loss-measured"] = recovered["event_count"]==1 and len(store.read_events("2026-01-01T00:00:00Z","2027-01-01T00:00:00Z"))==2
    elapsed=time.monotonic()-start
    rpo=(incident-datetime.fromisoformat(first["occurred_at"])).total_seconds()
    result=dict(fixture=str(base),checks=checks,failed=sum(not v for v in checks.values()),git_commands=logs,
        source_git=dict(knowledge=original_head,capability=cap_head,device_a=a_head,device_b=b_head),
        snapshot=snapshot,sealed=sealed,recovered=recovered,opened_files=len(opened["files"]),
        RTO_seconds=elapsed,RPO_seconds=rpo,events_lost_after_backup=1,note_count=1000,approved_note_count=1,unapproved_draft_count=999,
        inert_capability_count=100,scope="local synthetic devices on one Windows host; bare Git preserved with no checkout; AESGCM separate synthetic key; not real second hardware, production ACL, remote provider or continuous RPO guarantee")
    with output.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(dict(failed=result["failed"],checks=len(checks),RTO_seconds=elapsed,RPO_seconds=rpo,fixture=str(base))))
    expected={"source-real-approved-read","real-unmerged-conflict-keeps-both","unmerged-stages-preserved","conflict-guard-refuses",
        "conflict-no-index-or-overwrite","changed-git-file-not-approved","corrupt-git-bundle-refused","ciphertext-key-and-body-absent",
        "knowledge-git-head-restored","capability-git-head-restored","both-concurrent-commits-recoverable","git-blob-raw-canonical-hashes",
        "1k-index-rebuilt-and-source-same","old-approval-not-installed","original-revocation-not-rolled-back","event-point-and-loss-measured"}
    assert result["failed"]==0 and set(checks)==expected


if __name__=="__main__":asyncio.run(main())
