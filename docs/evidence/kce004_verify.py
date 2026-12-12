"""固定源码运行环境并保存 KCE-004 的实际测试结果。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
command = [sys.executable, "ci/check.py"]
environment = os.environ.copy()
environment.update(PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
started = time.perf_counter()
result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=60)
record = dict(command=command, cwd=str(ROOT), environment_overrides={key: environment[key] for key in ("PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8")},
              exit_code=result.returncode, elapsed_seconds=round(time.perf_counter() - started, 3), stdout=result.stdout, stderr=result.stderr)
(ROOT / "docs/evidence/KCE-004-tests.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(result.stderr)
raise SystemExit(result.returncode)
