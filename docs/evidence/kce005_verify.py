"""保存本轮离线 CI 的实际结果；不覆盖 KCE-004 历史日志。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
environment = os.environ.copy()
environment.update(PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
command = [sys.executable, "ci/check.py"]
started = time.perf_counter()
result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=60)
record = dict(command=command, cwd=str(ROOT), exit_code=result.returncode,
              elapsed_seconds=round(time.perf_counter()-started, 3), stdout=result.stdout, stderr=result.stderr)
(ROOT / "docs/evidence/KCE-005-tests.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(result.stderr)
raise SystemExit(result.returncode)
