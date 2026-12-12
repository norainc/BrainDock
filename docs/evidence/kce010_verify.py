"""本轮最终 CI 与真实原生锁复审，保留旧阶段证据。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.apm import audit_apm_deployment
from kce_core.capabilities import capability_snapshot, build_registry

output = ROOT / "docs/evidence/KCE-010-tests.json"
if output.exists():
    raise RuntimeError("已有本轮最终证据，禁止覆盖")
environment = dict(os.environ, PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
started = time.perf_counter()
result = subprocess.run([sys.executable, str(ROOT / "ci/check.py")], cwd=ROOT, env=environment,
    capture_output=True, encoding="utf-8", timeout=180)
count = re.search(r"Ran (\d+) tests", result.stderr)
apm = json.loads((ROOT / "docs/evidence/KCE-010-apm.json").read_text(encoding="utf-8"))
audit = audit_apm_deployment(Path(apm["client_consumer"]), expected_lock_sha256=apm["lock_v1_sha256"], expected_files=apm["expected_files"])
examples = ROOT / "examples/skills"
snapshot = capability_snapshot(examples)
catalog = build_registry(examples, domain_id="synthetic-examples", expected_snapshot=snapshot).catalog()
paths = [*sorted((ROOT / "packages/kce_core").rglob("*.py")), *sorted((ROOT / "tests").glob("test_*.py")),
    *sorted((ROOT / "specs").glob("*.json")), *sorted(path for path in examples.rglob("*") if path.is_file()), ROOT / "ci/check.py"]
record = dict(command="runtime/g0/venv/Scripts/python.exe docs/evidence/kce010_verify.py", ci_command="runtime/g0/venv/Scripts/python.exe ci/check.py",
    exit_code=result.returncode, elapsed_seconds=round(time.perf_counter() - started, 3), test_count=int(count[1]) if count else None,
    stdout=result.stdout, stderr=result.stderr, post_review_native_audit=audit, example_snapshot_sha256=snapshot,
    example_count=len(catalog["capabilities"]), input_files={path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths})
output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({key: record[key] for key in ("exit_code", "test_count", "elapsed_seconds", "example_count")}))
raise SystemExit(result.returncode)
