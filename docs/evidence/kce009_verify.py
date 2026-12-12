"""本轮独立离线 CI 证据，不覆盖历史阶段。"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
environment = os.environ.copy()
environment.update(PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
started = time.perf_counter()
result = subprocess.run([sys.executable, str(ROOT / "ci/check.py")], cwd=ROOT, env=environment,
    capture_output=True, encoding="utf-8", timeout=180)
count = re.search(r"Ran (\d+) tests", result.stderr)
output = dict(command="runtime/g0/venv/Scripts/python.exe ci/check.py", exit_code=result.returncode,
    elapsed_seconds=time.perf_counter() - started, test_count=int(count[1]) if count else None,
    stdout=result.stdout, stderr=result.stderr)
(ROOT / "docs/evidence/KCE-009-tests.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({key: output[key] for key in ("exit_code", "test_count", "elapsed_seconds")}))
raise SystemExit(result.returncode)
