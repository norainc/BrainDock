"""独立当前源码CI回执，包含测试直接导入的本轮证据helper。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
output = ROOT / "docs/evidence" / sys.argv[1]
assert output.parent == ROOT / "docs/evidence" and output.suffix == ".json" and not output.exists()
paths = [*sorted((ROOT / "packages/kce_core").rglob("*.py")), *sorted((ROOT / "tests").glob("test_*.py")),
         *sorted((ROOT / "specs").glob("*.json")), *sorted((ROOT / "migrations").glob("*.sql"))]
paths += [path for path in (ROOT / "examples").rglob("*") if path.is_file()]
paths += [ROOT / "ci/check.py", ROOT / "pyproject.toml", Path(__file__),
          ROOT / "docs/evidence/kce014_full_authority_import.py"]
before = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
environment = dict(os.environ, PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
started = time.perf_counter()
command = [sys.executable, str(ROOT / "ci/check.py")]
result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=240)
count = re.search(r"Ran (\d+) tests", result.stderr)
unchanged = all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == value for p,value in before.items())
record = dict(command=command, exit_code=result.returncode, test_count=int(count[1]) if count else None,
              input_files=before, input_unchanged=unchanged, elapsed_seconds=time.perf_counter()-started,
              stdout=result.stdout, stderr=result.stderr, scope="current deterministic CI only; skipped cases remain skipped; no model/Token/G2 acceptance")
with output.open("x", encoding="utf-8") as file:
    json.dump(record, file, ensure_ascii=False, indent=2)
print(json.dumps({key: record[key] for key in ("exit_code", "test_count", "input_unchanged", "elapsed_seconds")}))
raise SystemExit(result.returncode or (0 if unchanged else 1))
