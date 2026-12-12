"""100个Schema有效的draft能力：目录/Git/密文恢复同快照，不执行能力。"""
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import yaml
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from g0_run import ROOT
sys.path.insert(0,str(ROOT/"packages"))
from kce_core.capabilities import build_registry,capability_snapshot
from kce_core.encrypted_backup import seal_files,unseal_files

output=ROOT/"docs/evidence/KCE-013-capability-recovery.json";assert not output.exists()
base=ROOT/"runtime/kce013"/datetime.now(timezone.utc).strftime("valid-cap-%Y%m%dT%H%M%S")
for name in ("capability","keys","backups","artifacts"):(base/name).mkdir(parents=True)
cap=base/"capability"
template=yaml.safe_load((ROOT/"examples/skills/knowledge-search/capability.yaml").read_text(encoding="utf-8"))
for i in range(100):
    name=f"synthetic-{i:03}";directory=cap/name;directory.mkdir()
    raw=("---\n"+yaml.safe_dump(dict(name=name,version="0.1.0",description="Synthetic draft recovery, never execute"))+"---\nSynthetic inert draft recovery.\n").encode()
    (directory/"SKILL.md").write_bytes(raw)
    manifest=template|dict(id=f"skill.recovery-{i:03}",name=name,source_ref="local-authored-synthetic:kce013",content_sha256=hashlib.sha256(raw).hexdigest())
    (directory/"capability.yaml").write_bytes(yaml.safe_dump(manifest).encode())
snapshot=capability_snapshot(cap)
catalog=build_registry(cap,domain_id="synthetic-cap-restore",expected_snapshot=snapshot).catalog()
environment={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP"}}
environment.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
def git(root,*arguments):
    assert root.resolve().is_relative_to(base.resolve())
    r=subprocess.run(["git","-c","user.name=KCE-Synthetic-Test","-c","user.email=kce@example.invalid","-c","core.autocrlf=false",
        "-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false","-C",str(root),*map(str,arguments)],env=environment,capture_output=True,timeout=60)
    assert r.returncode==0,r.stderr[-400:]
    return r.stdout
git(cap,"init","--initial-branch=main");git(cap,"add","--",*[p.name for p in cap.iterdir() if p.is_dir() and p.name!=".git"])
git(cap,"commit","-m","Synthetic valid draft capability recovery")
head=git(cap,"rev-parse","HEAD").decode().strip()
bundle=base/"artifacts/capability.bundle";git(cap,"bundle","create",bundle,"--all")
key=base/"keys/recovery.bin";key.write_bytes(AESGCM.generate_key(bit_length=256));key.chmod(0o600)
files={"snapshot/capability/"+p.relative_to(cap).as_posix():p for p in cap.rglob("*") if p.is_file() and ".git" not in p.relative_to(cap).parts}
files["git/capability.bundle"]=bundle
sealed=seal_files(files,base/"backups/cap.kceb",key_file=key,domain_id="synthetic-cap-restore")
opened=unseal_files(base/"backups/cap.kceb",base/"unsealed",key_file=key,domain_id="synthetic-cap-restore")
restored=base/"unsealed/snapshot/capability"
restored_catalog=build_registry(restored,domain_id="synthetic-cap-restore",expected_snapshot=snapshot).catalog()
git(base,"clone","--bare",base/"unsealed/git/capability.bundle",base/"restored.git");git(base/"restored.git","fsck","--full","--no-reflogs")
checks=dict(valid_catalog_100=len(catalog["capabilities"])==100,restored_catalog_identical=restored_catalog==catalog,
    immutable_source_snapshot=capability_snapshot(cap)==capability_snapshot(restored)==snapshot,
    draft_and_permissions_preserved=all(m["status"]=="draft" and m["permissions"]==dict(filesystem="none",network=False,database="none") for m in restored_catalog["capabilities"]),
    git_head_same=git(base/"restored.git","rev-parse","HEAD").decode().strip()==head,encrypted=sealed["encrypted"])
with output.open("x",encoding="utf-8") as f:json.dump(dict(fixture=str(base),checks=checks,failed=sum(not v for v in checks.values()),
    capability_snapshot=snapshot,git_head=head,sealed=sealed,file_count=len(opened["files"]),scope="100 valid draft Skill manifests, no execution/approval or APM reinstall"),f,ensure_ascii=False,indent=2)
print(json.dumps(dict(checks=len(checks),failed=sum(not v for v in checks.values()))));assert all(checks.values())
