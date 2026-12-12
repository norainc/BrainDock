"""Windows 新合成域的实际 BM 规范化、发布、版本与撤回验证。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.publication.authority import PublicationAuthority

BASE = ROOT / "runtime/kce007" / datetime.now(timezone.utc).strftime("host-%Y%m%dT%H%M%S")
checks = []


def check(name, passed):
    checks.append(dict(name=name, passed=bool(passed)))
    print(name + (": Pass" if passed else ": Fail"), flush=True)
    output = dict(fixture=str(BASE), checks=checks, failed=sum(not item["passed"] for item in checks),
                  scope="New synthetic Windows domain and actual fixed BM CLI. Not Windows multi-account/Harness deployment certification.")
    (ROOT / "docs/evidence/KCE-007-live-progress.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


async def rejected(name, code, awaitable):
    try:
        await awaitable
    except KCEError as error:
        check(name, error.code == code)
    else:
        check(name, False)


async def main():
    vault, runtime = BASE / "knowledge", BASE / "runtime"
    for path in (vault / "inbox", vault / "wiki", runtime):
        path.mkdir(parents=True)
    metadata = dict(id="KB-DRAFT-LIVE-001", title="Synthetic review note", type="concept", domain="engineering",
        topics=[], scope="personal", sensitivity="private", status="draft", confidence="supported", revision=1,
        created_at="2026-12-01", updated_at="2026-12-01", summary="Synthetic only", sources=["SRC-SYNTHETIC"],
        related=[], project_refs=[], embed=False)
    draft = vault / "inbox/proposal.md"
    draft.write_bytes(("---\n" + yaml.safe_dump(metadata) + "---\n\n# Synthetic\n\nKCE_REVIEW_SYNTHETIC_V1\n").encode("utf-8"))
    authority = PublicationAuthority.bootstrap(vault, "synthetic-review")
    backend = BasicMemoryCLI(vault, runtime / "bm")
    reader = KnowledgeAdapter(vault, "synthetic-review", backend, authority.lookup)
    check("draft-not-a-publication", authority.lookup(metadata["id"]) is None)
    candidate = await asyncio.to_thread(authority.prepare, "inbox/proposal.md", "wiki/published.md", normalizer=backend.normalize)
    check("real-bm-candidate-normalized", Path(candidate["candidate_vault"]).joinpath("wiki/published.md").is_file())
    result = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
    check("real-bm-publication-active", result["state"] == "active" and result["revision"] == 1)
    initial_draft_sha = authority.status(result["id"])["draft_sha256"]
    read = await reader.read(result["id"])
    check("actual-published-id-revision-source", read["revision"] == 1 and read["sources"] == ["SRC-SYNTHETIC"] and "KCE_REVIEW_SYNTHETIC_V1" in read["content"])
    path = vault / "wiki/published.md"
    original = path.read_bytes()
    path.write_bytes(original + b"UNREVIEWED_EXTERNAL_CHANGE")
    await rejected("external-edit-denied-before-bm", "FORBIDDEN", reader.read(result["id"]))
    check("external-edit-marked-stale", authority.status(result["id"])["validity"] == "stale")
    path.write_bytes(original)  # 仅本次夹具恢复精确已批准字节。
    draft.write_bytes(draft.read_bytes().replace(b"KCE_REVIEW_SYNTHETIC_V1", b"KCE_REVIEW_SYNTHETIC_V2"))
    update = await asyncio.to_thread(authority.prepare, "inbox/proposal.md", "wiki/published.md", normalizer=backend.normalize,
                                    asset_id=result["id"], expected_revision=1, expected_checksum=result["checksum"])
    second = await authority.approve(update["candidate_id"], update["sha256"], indexer=backend.index, backend=backend)
    check("real-bm-revision-two-and-new-epoch", second["revision"] == 2 and second["access_epoch"] > result["access_epoch"])
    check("actual-preimage-preserved", any(file.read_bytes() == original for file in (vault / ".knowledge/history").glob("*.md")))
    entered, proceed = asyncio.Event(), asyncio.Event()
    class Paused:
        async def read(self, relative):
            output = await backend.read(relative)
            entered.set()
            await proceed.wait()
            return output
    reader.backend = Paused()
    pending = asyncio.create_task(reader.read(result["id"]))
    await entered.wait()
    authority.revoke(result["id"], expected_revision=2)
    proceed.set()
    await rejected("in-flight-read-revoked", "FORBIDDEN", pending)
    await rejected("future-read-revoked", "FORBIDDEN", reader.read(result["id"]))
    authority.revoke(result["id"], expected_revision=2, delete=True)
    check("delete-tombstone-and-retained-history", not path.exists() and authority.status(result["id"])["state"] == "deleted")
    check("frozen-original-draft-verifiable", hashlib.sha256((vault / ".knowledge/candidates" / candidate["candidate_id"] / "draft.md").read_bytes()).hexdigest() == initial_draft_sha)
    output = dict(fixture=str(BASE), checks=checks, failed=sum(not item["passed"] for item in checks),
                  scope="Actual Windows BM 1.0.0 public CLI and new synthetic review domain; not full OS/Harness, remote Git or production certification.")
    (ROOT / "docs/evidence/KCE-007-live.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(bool(output["failed"]))


if __name__ == "__main__":
    asyncio.run(main())
