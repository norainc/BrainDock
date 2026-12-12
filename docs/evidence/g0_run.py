"""Run one reviewed G0 command with project-local configuration and capture output."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime" / "g0"
ENV = {k: v for k, v in os.environ.items() if k.upper() in {
    "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA"}}
ENV.update(BASIC_MEMORY_CONFIG_DIR=str(RUNTIME / "bm-config"),
           BASIC_MEMORY_AUTO_UPDATE="false",
           BASIC_MEMORY_HOME=str(RUNTIME / "vault"),
           BASIC_MEMORY_LOGFIRE_ENABLED="false", BASIC_MEMORY_LOGFIRE_SEND_TO_LOGFIRE="false",
           BASIC_MEMORY_DEFAULT_SEARCH_TYPE="text", HF_HUB_OFFLINE="1",
           TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1", APM_DISABLE_TRUSTSTORE="1",
           APM_HOME=str(RUNTIME / "apm-home"), XDG_CONFIG_HOME=str(RUNTIME / "config"),
           XDG_CACHE_HOME=str(RUNTIME / "cache"), NO_COLOR="1", PYTHONUTF8="1")

def run(name, args, cwd=ROOT, timeout=60, input_text=None):
    started = time.perf_counter()
    result = subprocess.run(args, cwd=cwd, env=ENV, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=timeout, input=input_text)
    record = {"command": args, "cwd": str(cwd), "exit_code": result.returncode,
              "elapsed_seconds": round(time.perf_counter() - started, 3),
              "stdout": result.stdout, "stderr": result.stderr}
    (ROOT / "docs" / "evidence" / (name + ".json")).write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record

if __name__ == "__main__":
    name, program, *args = sys.argv[1:]
    executable = RUNTIME / "venv" / "Scripts" / (program + ".exe")
    result = run(name, [str(executable), *args])
    print(json.dumps(result, ensure_ascii=False, indent=2))
