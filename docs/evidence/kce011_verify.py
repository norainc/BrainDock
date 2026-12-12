"""KCE-011 当前离线 CI；独立文件名留存历史，不重跑旧阶段入口。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
output = ROOT / "docs/evidence" / (sys.argv[1] if len(sys.argv) == 2 else "KCE-011-tests.json")
if output.parent != ROOT / "docs/evidence" or output.suffix != ".json" or output.exists():
    raise RuntimeError("证据须为本目录新 JSON 文件，禁止覆盖")
paths = [*sorted((ROOT / "packages/kce_core").rglob("*.py")), *sorted((ROOT / "tests").glob("test_*.py")),
    *sorted((ROOT / "specs").glob("*.json")), *sorted((ROOT / "migrations").glob("*.sql")), ROOT / "ci/check.py"]
paths += [path for path in (ROOT / "examples").rglob("*") if path.is_file()]
before = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
environment = dict(os.environ, PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
started = time.perf_counter()
result = subprocess.run([sys.executable, str(ROOT / "ci/check.py")], cwd=ROOT, env=environment,
    capture_output=True, encoding="utf-8", timeout=180)
count = re.search(r"Ran (\d+) tests", result.stderr)
unchanged = all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest for name, digest in before.items())
record = dict(command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce011_verify.py",
    ci_command="runtime/g0/venv/Scripts/python.exe ci/check.py", exit_code=result.returncode,
    test_count=int(count[1]) if count else None, input_unchanged=unchanged,
    elapsed_seconds=round(time.perf_counter() - started, 3), stdout=result.stdout, stderr=result.stderr,
    input_files=before, limitations=["确定性内部组件测试，不是30+真实模型Token/质量验收", "无安装、执行代理、部署或真实资料"])
output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({key: record[key] for key in ("exit_code", "test_count", "input_unchanged", "elapsed_seconds")}))
raise SystemExit(result.returncode or (0 if unchanged else 1))
