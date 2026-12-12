"""最终加密库对冻结1k快照和Git bundle重新封存/解封，独立新目录hash核验。"""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
from g0_run import ROOT
sys.path.insert(0,str(ROOT/"packages"))
from kce_core.encrypted_backup import seal_files,unseal_files
from kce_core.recovery import _root

output=ROOT/"docs/evidence/KCE-013-seal-final.json"
assert not output.exists()
prior=json.loads((ROOT/"docs/evidence/KCE-013-disaster-second.json").read_text(encoding="utf-8"))
assert prior["failed"]==0 and len(prior["checks"])==16
fixture=_root(prior["fixture"]);assert fixture.is_relative_to(_root(ROOT/"runtime/kce013"))
base=ROOT/"runtime/kce013"/datetime.now(timezone.utc).strftime("finalseal-%Y%m%dT%H%M%S")
(base/"backups").mkdir(parents=True)
snapshot=fixture/"runtime/snapshots/disaster"
assert hashlib.sha256((snapshot/"manifest.json").read_bytes()).hexdigest()==prior["snapshot"]["manifest_sha256"]
manifest=json.loads((snapshot/"manifest.json").read_text(encoding="utf-8"))
assert all(hashlib.sha256((snapshot/name).read_bytes()).hexdigest()==item["sha256"] for name,item in manifest["files"].items())
files={"snapshot/"+p.relative_to(snapshot).as_posix():p for p in snapshot.rglob("*") if p.is_file()}
files|={"git/"+n+".bundle":fixture/"artifacts"/(n+".bundle") for n in ("knowledge","capability")}
key=fixture/"independent-keys/recovery-key.bin"
sealed=seal_files(files,base/"backups/domain.kceb",key_file=key,domain_id="synthetic-disaster")
opened=unseal_files(base/"backups/domain.kceb",base/"unsealed",key_file=key,domain_id="synthetic-disaster")
checks=dict(all_frozen_files_same=set(opened["files"])==set(files) and all(hashlib.sha256(p.read_bytes()).hexdigest()==opened["files"][name] for name,p in files.items()),
    actual_cipher_sha=sealed["sha256"]==hashlib.sha256((base/"backups/domain.kceb").read_bytes()).hexdigest(),
    no_key_or_body_in_cipher=key.read_bytes() not in (base/"backups/domain.kceb").read_bytes() and b"DISASTER_APPROVED_PROOF" not in (base/"backups/domain.kceb").read_bytes(),
    encrypted_true=sealed["encrypted"] is True,quarantined=opened["approval_restored"] is False)
result=dict(fixture=str(base),source_fixture=str(fixture),checks=checks,failed=sum(not v for v in checks.values()),sealed=sealed,
    library_sha256=hashlib.sha256((ROOT/"packages/kce_core/encrypted_backup.py").read_bytes()).hexdigest(),file_count=len(files))
with output.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
print(json.dumps(dict(failed=result["failed"],checks=len(checks),file_count=len(files))))
assert all(checks.values())
