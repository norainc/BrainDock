"""验收专用：在真实公开BM读回后暂停一次，让管理员并发撤权。"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from kce014_full_authority_import import checked
from kce_core.adapters.basic_memory import BasicMemoryMCP


def main():
    assert sys.flags.isolated
    config, barrier = checked(Path(sys.argv[1]).absolute()), checked(Path(sys.argv[2]).absolute())
    target = sys.argv[3]
    assert config.parent.is_relative_to(ROOT / 'runtime/kce012')
    assert barrier == config.parent / 'runtime/concurrent-read'
    original, used = BasicMemoryMCP.read, False
    with (barrier / 'server-started.json').open('x', encoding='utf-8') as file:
        json.dump(dict(pid=os.getpid()), file)
    async def delayed(self, relative):
        nonlocal used
        result = await original(self, relative)
        if relative == target and (barrier / 'arm').exists() and not used:
            used = True
            with (barrier / 'read-ready.tmp').open('x', encoding='utf-8') as file:
                json.dump(dict(phase='after_actual_public_bm_read',
                    content_sha256=hashlib.sha256(result['content'].encode()).hexdigest()), file)
            assert not (barrier / 'read-ready.json').exists()
            os.replace(barrier / 'read-ready.tmp', barrier / 'read-ready.json')
            start = time.monotonic()
            while not (barrier / 'release').exists():
                if time.monotonic() - start > 30:
                    raise RuntimeError('bounded test barrier timed out')
                await asyncio.sleep(0.02)
            checked(barrier / 'release')
        return result
    BasicMemoryMCP.read = delayed
    sys.argv = ['kce-mcp.py', '--config', str(config)]
    runpy.run_path(str(ROOT / 'scripts/kce-mcp.py'), run_name='__main__')


if __name__ == '__main__':
    main()
