"""固定无网络容器内的新合成密文恢复及模型/另一域无挂载边界。"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0,"/app/packages")
from kce_core.encrypted_backup import unseal_files
from kce_core.recovery import restore_snapshot
from kce_core.errors import KCEError
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.reconciliation import reconcile


async def main():
    stage=sys.argv[1];checks={}
    assert stage in {"admin","model"}
    checks["nonroot-uid"]=os.geteuid()==(10002 if stage=="admin" else 10003)
    status=Path("/proc/self/status").read_text()
    checks["no-capabilities"]="CapEff:\t0000000000000000" in status
    checks["no-new-privileges"]="NoNewPrivs:\t1" in status
    checks["no-docker-socket"]=not Path("/var/run/docker.sock").exists()
    checks["original-source-not-mounted"]=not Path("/original").exists()
    if stage=="admin":
        key=Path("/private/recovery-key.bin");key.write_bytes(Path("/key-input").read_bytes());key.chmod(0o600)
        from kce_core.encrypted_backup import _key
        checks["key-owner-and-0600"]=_key(key)[0]==key and key.stat().st_uid==10002
        start=time.monotonic()
        opened=unseal_files(Path("/backup/domain.kceb"),Path("/output/unsealed"),key_file=key,domain_id="synthetic-disaster")
        snapshot=Path("/output/unsealed/snapshot")
        digest=hashlib.sha256((snapshot/"manifest.json").read_bytes()).hexdigest()
        recovered=restore_snapshot(snapshot,Path("/output/domain"),domain_id="synthetic-disaster",manifest_sha256=digest)
        vault=Path("/output/domain/knowledge")
        backend=BasicMemoryCLI(vault,Path("/state/bm"),index_timeout_seconds=600)
        result=await reconcile(vault,backend.index)
        read=await backend.read("wiki/seed.md")
        checks["real-1k-index-rebuild"]=result["note_count"]==1000 and "DISASTER_APPROVED_PROOF" in read["content"]
        checks["approval-not-installed"]=not (vault/".knowledge").exists()
        checks["event-integrity-count"]=recovered["event_integrity"]=="ok" and recovered["event_count"]==1
        checks["both-git-bundles-decrypted"]=all((Path("/output/unsealed/git")/(n+".bundle")).is_file() for n in ("knowledge","capability"))
        elapsed=time.monotonic()-start
    else:
        for name,path in (("key","/key-input"),("admin-key","/private/recovery-key.bin"),("backup","/backup/domain.kceb"),
                          ("restored-source","/output/domain/knowledge/wiki/seed.md"),("other-domain","/company/sentinel")):
            try:Path(path).read_bytes()
            except (OSError,PermissionError):checks[name+"-not-accessible"]=True
            else:checks[name+"-not-accessible"]=False
        elapsed=None
        try:Path("/private/recovery-key.bin").read_bytes()
        except PermissionError:checks["actual-other-uid-key-EACCES"]=True
        except OSError:checks["actual-other-uid-key-EACCES"]=False
        else:checks["actual-other-uid-key-EACCES"]=False
    print(json.dumps(dict(stage=stage,checks=checks,failed=sum(not v for v in checks.values()),elapsed_seconds=elapsed)))
    assert all(checks.values())


if __name__=="__main__":asyncio.run(main())
