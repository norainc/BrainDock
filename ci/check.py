"""可供本地及后续 CI 调用的离线检查；不安装依赖，不连接外部服务。"""
import ast
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
(ROOT / "runtime").mkdir(exist_ok=True)
environment = os.environ.copy()
environment.update(PYTHONPATH=str(ROOT / "packages"), PYTHONDONTWRITEBYTECODE="1")
for path in [*(ROOT / "packages/kce_core").rglob("*.py"), *(ROOT / "tests").glob("test_*.py")]:
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
for arguments in (["-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
                  ["-m", "kce_core", "doctor", "--config", "examples/deployment.yaml"],
                  ["-m", "kce_core", "kb", "validate", "--file", "examples/knowledge-note.md", "--file", "examples/source-note.md"]):
    result = subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment)
    if result.returncode:
        raise SystemExit(result.returncode)
