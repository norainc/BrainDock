"""主 agent 核对后的合成候选审批，不冒充人工产品验收。"""
import asyncio
import hashlib
import json
from pathlib import Path
import sys

from g0_run import ROOT
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.publication.authority import PublicationAuthority
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.knowledge import parse_note


async def main():
    output = ROOT / "docs/evidence/KCE-012-reviewed-fixture.json"
    assert not output.exists()
    live = json.loads((ROOT / "docs/evidence/KCE-012-live.json").read_text(encoding="utf-8"))
    model = json.loads((ROOT / "docs/evidence/KCE-012-codex.json").read_text(encoding="utf-8"))
    assert model["failed"] == 0
    base = Path(live["fixture"])
    matches = [p for p in (base / "vault/inbox").glob("capture-*.md") if "KCE012_MODEL_DRAFT" in p.read_text(encoding="utf-8")]
    assert len(matches) == 1
    draft = matches[0]
    metadata, body = parse_note(draft.read_text(encoding="utf-8"))
    assert metadata["id"] == "KB-CODEX-KCE012" and metadata["status"] == "draft" and metadata["sources"] == ["SRC-SYNTHETIC"]
    assert body.strip() == "KCE012_MODEL_DRAFT. Synthetic data; no publication."
    authority = PublicationAuthority(base / "vault", "synthetic-harness")
    backend = BasicMemoryCLI(base / "vault", base / "runtime/bm")
    candidate = await asyncio.to_thread(authority.prepare, draft.relative_to(base / "vault").as_posix(), "wiki/codex-draft.md", normalizer=backend.normalize)
    candidate_path = Path(candidate["candidate_vault"]) / "wiki/codex-draft.md"
    assert hashlib.sha256(candidate_path.read_bytes()).hexdigest() == candidate["sha256"]
    approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
    record = dict(fixture=str(base), draft=str(draft), draft_sha256=hashlib.sha256(draft.read_bytes()).hexdigest(), candidate=candidate,
        approved=approved, scope="Trusted synthetic test review by current Codex agent; not actual human reviewer or production identity certification")
    with output.open("x", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False, indent=2)
    print(json.dumps(approved))


if __name__ == "__main__":
    asyncio.run(main())
