"""受信只读 MCP 启动器（python -I -m kce_core.entrypoints.mcp）。"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys


def main(argv: list[str] | None = None) -> int:
    if not sys.flags.isolated:
        print("braindock-mcp requires python -I", file=sys.stderr)
        return 3

    from ..adapters.harness_mcp import run_stdio
    from ..harness import load_gateway

    parser = argparse.ArgumentParser(prog="python -I -m kce_core.entrypoints.mcp")
    parser.add_argument("--config", required=True)
    parser.add_argument("--derived-fts", action="store_true")
    parser.add_argument("--governance-mode", choices=["strict", "draft_visible"], default="strict")
    args = parser.parse_args(argv)

    async def serve() -> None:
        gateway = load_gateway(
            Path(args.config),
            use_derived_fts=args.derived_fts,
            governance_mode=args.governance_mode,
        )
        async with gateway.router.adapter.backend.connect() as backend:
            gateway.router.adapter.backend = backend
            await backend.ready()
            gateway.prepare_observatory()
            await run_stdio(gateway)

    try:
        asyncio.run(serve())
        return 0
    except Exception:
        print("BrainDock gateway unavailable; inspect trusted deployment locally", file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())
