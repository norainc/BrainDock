"""最终离线CI输入绑定；不覆盖历史，不把组件通过当G2完成。"""
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from g0_run import ENV


def inputs():
    paths = [ROOT / name for name in ("pyproject.toml", "ci/check.py", "scripts/kce-mcp.py", "scripts/kce-reviewer.py")]
    paths += sorted((ROOT / "packages/kce_core").rglob("*.py")) + sorted((ROOT / "tests").glob("test_*.py"))
    paths += sorted((ROOT / "specs").glob("*.json")) + sorted((ROOT / "migrations").glob("*.sql"))
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "final"
    assert phase.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-tests-"+phase+"-20261202.json")
    assert not destination.exists()
    before = inputs()
    for path in (ROOT / "docs/evidence").glob("kce014_*.py"):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    command = [sys.executable, "-X", "utf8", str(ROOT / "ci/check.py")]
    result = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8", timeout=180)
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), command=command, exit_code=result.returncode,
        stdout=result.stdout, stderr=result.stderr, source_files=before, input_unchanged=before == inputs(),
        scope="当前源码离线CI；不重跑模型/OS/性能，不是A01-A14/A17整体验收")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(exit_code=result.returncode, input_unchanged=report["input_unchanged"], report=str(destination))))
    assert result.returncode == 0 and report["input_unchanged"]


if __name__ == "__main__":
    main()
