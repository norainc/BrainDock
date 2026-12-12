"""固定合成容器入口：同一派生状态完成公开索引命令后再启动 MCP。"""
import os
import subprocess
import sys
from datetime import datetime, timezone

print("G0_INDEX_START " + datetime.now(timezone.utc).isoformat(), file=sys.stderr, flush=True)
subprocess.run([sys.executable, "-m", "basic_memory.cli.main", "project", "index", "main"],
               stdin=subprocess.DEVNULL, stdout=sys.stderr, check=True)
print("G0_INDEX_READY " + datetime.now(timezone.utc).isoformat(), file=sys.stderr, flush=True)
os.execv(sys.executable, [sys.executable, "-m", "basic_memory.cli.main", "mcp", "--project", "main"])
