"""BrainDock 只读 Prompt Hook 模块入口（python -I -m kce_core.entrypoints.hook）：零写权、永不崩溃宿主。"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys


class _ReadOnlyVaultBackend:
    """只读本地快照读取器；配合 PublicationAuthority 逐条验哈希，绝不提供写接口。"""

    def __init__(self, root: Path, limit: int = 1024 * 1024):
        self.root = root
        self.limit = limit

    async def read(self, relative: str) -> dict:
        from ..knowledge import read_note_bytes, safe_note_path

        path = safe_note_path(self.root, relative)
        raw = read_note_bytes(path, self.limit)
        return dict(content=raw.decode("utf-8"), checksum=hashlib.sha256(raw).hexdigest())

    async def search(self, query: str) -> dict:
        from ..errors import KCEError

        raise KCEError("UNSUPPORTED", "只读钩子仅走派生 FTS5")


async def _run(config_path: Path, harness: str, prompt: str) -> str:
    if not config_path.is_absolute():
        return "{}"
    from ..deployment import load_deployment
    from ..derived_fts import DerivedFTSIndex
    from ..knowledge import KnowledgeAdapter
    from ..prompt_hook import evaluate_prompt_hook, format_hook_output
    from ..publication.authority import PublicationAuthority
    from ..publication.io import checked
    from ..router import KnowledgeRouter
    from ..wiki import WikiService

    deployment = load_deployment(checked(config_path.parent, config_path.name))
    authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)
    fts = DerivedFTSIndex(deployment.runtime_root / "derived_fts.sqlite3", deployment.domain_id, auto_sync=True)
    adapter = KnowledgeAdapter(
        deployment.knowledge_root,
        deployment.domain_id,
        _ReadOnlyVaultBackend(deployment.knowledge_root),
        authority.lookup,
    )
    router = KnowledgeRouter(WikiService(adapter), derived_fts=fts, authority=authority, governance_mode="strict")
    result = await evaluate_prompt_hook(prompt, router)
    return format_hook_output(result, harness=harness)


def main(argv: list[str] | None = None) -> int:
    if not sys.flags.isolated:
        print("{}")
        return 0
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -I -m kce_core.entrypoints.hook")
    parser.add_argument("--config", required=True)
    parser.add_argument("--harness", choices=["codex", "claude"], default="codex")
    args = parser.parse_args(argv)
    try:
        raw_stdin = sys.stdin.read()
        payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
        prompt = payload.get("prompt", "") if isinstance(payload, dict) else ""
        print(asyncio.run(_run(Path(args.config), args.harness, prompt)))
    except Exception:
        print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
