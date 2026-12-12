"""主agent当前源码/全部原始回执与现场亲核；不代替真实设备和G2门禁。"""
from datetime import datetime,timezone
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import sqlite3
import sys
from g0_run import ROOT
sys.path.insert(0,str(ROOT/"packages"))
from kce_core.knowledge import parse_note
from kce_core.publication.authority import PublicationAuthority
from kce_core.reconciliation import require_clean_git
from kce_core.errors import KCEError
from kce_core.recovery import _root

EVIDENCE=ROOT/"docs/evidence"
def read(name):return json.loads((EVIDENCE/name).read_text(encoding="utf-8"))
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

output=_root(EVIDENCE/(sys.argv[1] if len(sys.argv)>1 else "KCE-013-final-delivery.json"))
assert output.parent==_root(EVIDENCE) and output.suffix==".json" and not output.exists()
ci=read("KCE-013-tests-final-all.json");native=read("KCE-013-disaster-second.json");sealed=read("KCE-013-seal-final.json")
caps=read("KCE-013-capability-recovery.json");os_result=read("KCE-013-os-second.json");audit=read("KCE-013-crypto-audit.json")
checks=dict(ci214=ci["exit_code"]==0 and ci["test_count"]==214 and ci["input_unchanged"] and "skipped=" not in ci["stderr"],
    ci_source_current=all(digest(ROOT/name)==sha for name,sha in ci["input_files"].items()),
    native16=native["failed"]==0 and len(native["checks"])==16 and all(native["checks"].values()),
    sealed5=sealed["failed"]==0 and len(sealed["checks"])==5 and all(sealed["checks"].values()),
    capability6=caps["failed"]==0 and len(caps["checks"])==6 and all(caps["checks"].values()),
    os21=os_result["failed"]==0 and sum(len(r["result"]["checks"]) for r in os_result["records"])==21
        and all(r["exit_code"]==0 and r["result"]["failed"]==0 and all(r["result"]["checks"].values()) for r in os_result["records"]),
    crypto_records=len(audit["records"])==2 and {r["platform"] for r in audit["records"]}=={"windows","linux"}
        and all(r["version"]=="50.0.2" and len(r["files"])==121 for r in audit["records"]),
    sealed_final_library=sealed["library_sha256"]==digest(ROOT/"packages/kce_core/encrypted_backup.py"),
    root_still_not_git=not (ROOT/".git").exists())
fixture=_root(native["fixture"]);assert fixture.is_relative_to(_root(ROOT/"runtime/kce013"))
authority=PublicationAuthority(fixture/"knowledge","synthetic-disaster")
state=authority._state()
seed_raw=(fixture/"knowledge/wiki/seed.md").read_bytes()
seed_id=parse_note(seed_raw.decode("utf-8"))[0]["id"]
checks["original_revocation_current"]=state["records"].get(seed_id,{}).get("state")=="revoked"
snapshot=fixture/"runtime/snapshots/disaster"
sealed_root=_root(sealed["fixture"]);assert sealed_root.is_relative_to(_root(ROOT/"runtime/kce013"))
manifest_sha=native["snapshot"]["manifest_sha256"]
checks["frozen_manifest_original_binding"] = digest(snapshot/"manifest.json")==digest(sealed_root/"unsealed/snapshot/manifest.json")==manifest_sha
manifest=json.loads((snapshot/"manifest.json").read_text(encoding="utf-8"))
checks["frozen_payload_original_binding"]=all(
    {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}==set(manifest["files"])|{"manifest.json"}
    and all(digest(root/name)==item["sha256"] for name,item in manifest["files"].items())
    for root in (snapshot,sealed_root/"unsealed/snapshot"))
checks["native_ciphertext_binding"]=digest(fixture/"backups/domain.kceb")==native["sealed"]["sha256"]
checks["git_bundles_frozen_across_seals"]=all(
    digest(fixture/"artifacts"/(name+".bundle"))==digest(fixture/"restore/unsealed/git"/(name+".bundle"))==digest(sealed_root/"unsealed/git"/(name+".bundle"))
    for name in ("knowledge","capability"))
checks["native_restored_no_approval_control"]=not (fixture/"restore/domain/knowledge/.knowledge").exists()
try:require_clean_git(fixture/"device-b")
except KCEError as error:checks["conflict_still_preserved"]=error.code=="CONFLICT"
else:checks["conflict_still_preserved"]=False
os_fixture=_root(os_result["fixture"]);assert os_fixture.is_relative_to(_root(ROOT/"runtime/kce013"))
checks["os_no_approval_control"]=not (os_fixture/"admin-output/domain/knowledge/.knowledge").exists()
source_note=(fixture/"knowledge/wiki/seed.md").read_bytes()
checks["all_actual_seed_bytes_equal"]=all(p.read_bytes()==source_note for p in
    (fixture/"restore/domain/knowledge/wiki/seed.md",os_fixture/"admin-output/domain/knowledge/wiki/seed.md"))
for label,path in (("native",fixture/"restore/domain/events/observatory.sqlite3"),("os",os_fixture/"admin-output/domain/events/observatory.sqlite3")):
    connection=sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    try:checks[label+"_event_integrity_count"]=connection.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and connection.execute("SELECT count(*) FROM event_log").fetchone()==(1,)
    finally:connection.close()
paths=[ROOT/"README.md",ROOT/"pyproject.toml",ROOT/"ci/check.py"]
paths+=sorted((ROOT/"packages/kce_core").rglob("*.py"))+sorted((ROOT/"tests").glob("test_*.py"))
paths+=sorted((ROOT/"docs").glob("[0-9][0-9]-*.md"))+sorted(EVIDENCE.glob("kce013_*.py"))
paths += [EVIDENCE/"KCE-013-recovery-final.md",EVIDENCE/"KCE-013-review-final.md",ROOT/"docs/superpowers/plans/2026-12-01-kce013-recovery.md"]
result=dict(verified_at=datetime.now(timezone.utc).isoformat(),checks=checks,failed=sum(not v for v in checks.values()),
    source_files={p.relative_to(ROOT).as_posix():digest(p) for p in paths},
    environment=dict(system=platform.system(),release=platform.release(),machine=platform.machine(),python=platform.python_version(),logical_cpus=os.cpu_count(),
        basic_memory=metadata.version("basic-memory"),cryptography=metadata.version("cryptography"),sqlite=sqlite3.sqlite_version),
    raw_seed_sha256=hashlib.sha256(source_note).hexdigest(),canonical_lf_seed_sha256=hashlib.sha256(source_note.replace(b"\r\n",b"\n")).hexdigest(),
    limitations=["same physical Windows host, actual Linux UIDs/mounts rather than real second hardware/Windows multi-account", "local file Git remote, no production/cloud remote or long-term RPO guarantee", "G1/G2 and full product criteria not released"])
with output.open("x",encoding="utf-8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
print(json.dumps(dict(failed=result["failed"],checks=len(checks),source_files=len(result["source_files"]))))
assert all(checks.values())
