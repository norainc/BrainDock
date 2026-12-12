"""真实官方索引重复运行、数据变化、pending外改及ignore漂移验收。"""
raise SystemExit("Retired experiment; immutable source/results retained in KCE-014-index-worker-retired-source-20261203.zip")
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError
from kce_core.knowledge import parse_note
from kce_core.publication.authority import PublicationAuthority
from kce014_index_client import IndexWorker


async def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "initial"
    assert phase.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-index-worker-probe-20261203.json" if phase == "initial"
        else "docs/evidence/KCE-014-index-worker-probe-"+phase+"-20261203.json")
    assert not destination.exists()
    base = ROOT / "runtime/kce014" / ("index-worker-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    source_names = ["docs/evidence/kce014_index_worker.py", "docs/evidence/kce014_index_client.py", "docs/evidence/kce014_index_probe.py",
        "packages/kce_core/publication/authority.py", "packages/kce_core/publication/io.py", "packages/kce_core/adapters/basic_memory_cli.py"]
    sources = {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in source_names}
    original = ROOT / "runtime/kce009/eval-20261201T084549/vault/published/KB-KCE009-0001.md"
    metadata, body = parse_note(original.read_text(encoding="utf-8"))
    checks, runs = {}, []
    for name in ("repeat/vault/wiki", "pending/vault/wiki", "pending/vault/inbox"):
        (base / name).mkdir(parents=True)
    vault = base / "repeat/vault"
    note = vault / "wiki/seed.md"
    note.write_bytes(original.read_bytes())
    backend = BasicMemoryCLI(vault, base / "repeat/bm")
    await backend.index()  # 原有已审隔离CLI准备profile/ignore，非跳过真实索引。
    async with IndexWorker(backend) as worker:
        await worker.index()
        async with backend.connect() as bm:
            first = await bm.read("wiki/seed.md")
            checks["first_index_real_read_exact"] = first["content"].encode() == note.read_bytes()
            edited = note.read_bytes()+b"\nINDEX_WORKER_AFTER_CHANGE"
            note.write_bytes(edited)
            await worker.index()
            second = await bm.read("wiki/seed.md")
            checks["second_index_changed_read_exact"] = second["content"].encode() == note.read_bytes() and "INDEX_WORKER_AFTER_CHANGE" in second["content"]
        checks["repeat_threads_do_not_accumulate"] = worker.records[1]["remaining_threads"] <= worker.records[0]["remaining_threads"]
        checks["worker_identity_bound"] = bool(worker.instance) and worker.worker_pid > 0
        runs.extend(worker.records)
    checks["repeat_worker_closed"] = worker.process.returncode == 0
    # pending期间实际外改；官方索引必须保留外改并让approve隔离，不能覆盖回旧候选。
    vault = base / "pending/vault"
    metadata.pop("permalink", None)
    metadata["status"] = "draft"
    (vault / "inbox/draft.md").write_text("---\n"+yaml.safe_dump(metadata, allow_unicode=True)+"---\n"+body, encoding="utf-8", newline="\n")
    authority = PublicationAuthority.bootstrap(vault, "worker-pending")
    backend = BasicMemoryCLI(vault, base / "pending/bm")
    candidate = await asyncio.to_thread(authority.prepare, "inbox/draft.md", "wiki/published.md", normalizer=backend.normalize)
    await backend.index()
    target = vault / "wiki/published.md"
    async with IndexWorker(backend) as pending_worker, backend.connect() as bm:
        external = None
        async def changed_before_index():
            nonlocal external
            external = target.read_bytes()+b"\nUNAPPROVED_WORKER_EXTERNAL_EDIT"
            target.write_bytes(external)
            await pending_worker.index()
        try:
            await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=changed_before_index, backend=bm)
            checks["pending_external_edit_rejected"] = False
        except KCEError as error:
            checks["pending_external_edit_rejected"] = error.code == "STALE_INDEX"
            pending_error = error.code
        checks["pending_external_bytes_preserved"] = target.read_bytes() == external
        state = authority.status(candidate["id"])
        checks["pending_record_exists_and_quarantined"] = bool(state) and state["state"] == "quarantined" and not state["readable"]
        checks["pending_not_active"] = authority.lookup(candidate["id"]) is None
        runs.extend(pending_worker.records)
    checks["pending_worker_closed"] = pending_worker.process.returncode == 0
    # 新进程故意漂移ignore，必须失败且保留漂移；实际pending未知结果不切回CLI重试。
    policy = backend.runtime / "profile-v1/.bmignore"
    drifted = policy.read_bytes()+b"SYNTHETIC_POLICY_DRIFT\n"
    policy.write_bytes(drifted)
    stopped = IndexWorker(backend)
    try:
        async with stopped:
            await stopped.index()
        checks["ignore_drift_refused"] = False
    except KCEError as error:
        checks["ignore_drift_refused"] = error.code == "UNAVAILABLE"
    checks["ignore_drift_preserved"] = policy.read_bytes() == drifted
    checks["failed_worker_closed"] = stopped.process.returncode is not None
    checks["source_unchanged"] = all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == digest for name, digest in sources.items())
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), source_sha256=sources,
        pending_error_code=pending_error,
        checks=checks, runs=runs, failed=sum(not value for value in checks.values()),
        scope="测试专属隔离进程主线程重复官方CLI，真实第二次变更读回与pending外改保留；非生产常驻服务/1000次稳定性或权限认证")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(fixture=str(base), failed=report["failed"], checks=len(checks), report=str(destination))))
    assert report["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
