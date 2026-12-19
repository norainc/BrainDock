"""受信只读启动器；部署配置由管理员固定，不能作为模型工具参数。"""
import sys

if not sys.flags.isolated:
    print("kce-mcp requires python -I", file=sys.stderr)
    raise SystemExit(3)

from pathlib import Path
import asyncio
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))
from kce_core.harness import load_gateway
from kce_core.adapters.harness_mcp import run_stdio

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--derived-fts", action="store_true")
parser.add_argument("--governance-mode", choices=["strict", "draft_visible"], default="strict")
args = parser.parse_args()


async def serve():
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
except Exception:
    print("KCE gateway unavailable; inspect trusted deployment locally", file=sys.stderr)
    raise SystemExit(5)
