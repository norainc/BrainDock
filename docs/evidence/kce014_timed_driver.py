"""仅诊断：原 BM 函数透明计时；不改变结果或第三方文件。"""
import runpy
import json
import os
import sys
import time

import basic_memory.mcp.tools.ranked_search as ranked

original = ranked.project_index_required


async def timed_readiness(*args, **kwargs):
    start = time.perf_counter()
    try:
        return await original(*args, **kwargs)
    finally:
        with open(os.environ.get("KCE014_DIAG_LOG", "/diagnostic/readiness.jsonl"), "a", encoding="utf-8") as log:
            log.write(json.dumps({"latency_ms": (time.perf_counter()-start)*1000}) + "\n")


ranked.project_index_required = timed_readiness
# 同进程先公开索引再启动 MCP，计时包装必须留在服务进程。
import subprocess
subprocess.run([sys.executable, "-m", "basic_memory.cli.main", "project", "index", "main"],
               stdin=subprocess.DEVNULL, stdout=sys.stderr, check=True)
sys.argv = ["bm", "mcp", "--project", "main"]
runpy.run_module("basic_memory.cli.main", run_name="__main__", alter_sys=True)
