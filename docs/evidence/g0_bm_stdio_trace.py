"""Trace synthetic BM protocol initialization only; never retain model data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

root = Path(__file__).resolve().parents[2]
env = dict(os.environ, BASIC_MEMORY_AUTO_UPDATE="false")
child = subprocess.Popen([str(root / "runtime/g0/venv/Scripts/bm.exe"), "mcp", "--project", "main"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
trace = root / "docs/evidence/G0-bm-stdio-trace.jsonl"
lock = threading.Lock()
def forward(source, target, direction):
    for line in iter(source.readline, b""):
        try:
            message = json.loads(line)
            if message.get("method") == "initialize" or (direction == "server" and message.get("id") == 0):
                with lock, trace.open("a", encoding="utf-8") as log:
                    log.write(json.dumps({"direction": direction, "message": message}) + "\n")
        except (ValueError, UnicodeError):
            pass
        target.write(line)
        target.flush()
def errors():
    for line in iter(child.stderr.readline, b""):
        sys.stderr.buffer.write(line)
        sys.stderr.buffer.flush()
for source, target, direction in [(sys.stdin.buffer, child.stdin, "client"), (child.stdout, sys.stdout.buffer, "server")]:
    threading.Thread(target=forward, args=(source, target, direction), daemon=True).start()
threading.Thread(target=errors, daemon=True).start()
sys.exit(child.wait())
