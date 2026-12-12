"""冻结当前验收输入；只读历史，新增独立回执，不赋予通过状态。"""
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    historical = json.loads((ROOT / "docs/evidence/KCE-013-final-delivery-verified.json").read_text(encoding="utf-8"))
    source = {name: sha(ROOT / name) for name in historical["source_files"]}
    assert source == historical["source_files"], "先核实013以来的源码变化，禁止沿用旧证据"
    fixture = ROOT / "runtime/kce009/eval-20261201T084549"
    tasks = fixture / "KCE-009-tasks.json"
    assert sha(tasks) == sha(ROOT / "docs/evidence/KCE-009-tasks.json")
    notes = {p.relative_to(fixture).as_posix(): sha(p) for p in sorted((fixture / "vault").rglob("*.md"))}
    assert len(notes) == 1000 and len(json.loads(tasks.read_bytes())["tasks"]) == 33
    versions = {name: importlib.metadata.version(name) for name in
                ("basic-memory", "mcp", "fastmcp", "PyYAML", "jsonschema", "cryptography")}
    commands = {}
    for name, args in {"git": ["git", "--version"], "awr": ["awr", "--version"],
                       "docker": ["docker", "version", "--format", "{{.Server.Version}}"],
                       "hardware": ["powershell", "-NoProfile", "-Command",
                           "Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json"]}.items():
        result = subprocess.run(args, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30)
        commands[name] = dict(command=args, exit_code=result.returncode, stdout=result.stdout.strip(), stderr=result.stderr.strip())
    report = dict(frozen_at=datetime.now(timezone.utc).isoformat(), task="KCE-014",
        python=platform.python_version(), os=platform.platform(), versions=versions, commands=commands,
        source_files=source, source_matches_013_final=True, tasks_sha256=sha(tasks), fixture=str(fixture), notes=notes,
        thresholds=dict(task_count_min=30, notes=1000, rounds_min=3, hot_p95_ms=500, full_p95_ms=1500,
            effective_hit="at_least_baseline", quality_drop_max_pp=5, real_context_token_reduction_median_min_percent=30),
        scope="冻结输入和既有来源一致性；不是本轮检索/模型/安全通过证据")
    destination = ROOT / "docs/evidence/KCE-014-frozen-input-20261202.json"
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), source_count=len(source), notes=len(notes), tasks_sha256=sha(tasks))))


if __name__ == "__main__":
    main()
