"""记录 KCE-007 当前 CI，不改写历史阶段结果。"""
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
command = [sys.executable, "ci/check.py"]
started = time.perf_counter()
result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=90)
matched = re.search(r"Ran (\d+) tests", result.stderr)
record = dict(command=command, cwd=str(ROOT), exit_code=result.returncode,
              test_count=int(matched[1]) if matched else None,
              elapsed_seconds=round(time.perf_counter() - started, 3), stdout=result.stdout, stderr=result.stderr)
(ROOT / "docs/evidence/KCE-007-tests.json").write_text(
    json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
print(result.stderr)
raise SystemExit(result.returncode)
