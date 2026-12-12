"""合成能力挂载与无网络边界；固定已有镜像，无安装，不认证完整 Harness。"""
import json
from pathlib import Path
import subprocess
import sys

from g0_run import ROOT, ENV

IMAGE = "sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a"

CODE = r'''
import hashlib, json, os
from pathlib import Path
import socket
import unittest
from kce_core.capabilities import build_registry, capability_snapshot
from kce_core.adapters.apm import audit_apm_deployment
from kce_core.errors import KCEError

checks = []
def check(name, condition):
    checks.append(dict(name=name, passed=bool(condition)))
def denied(name, operation):
    try:
        operation()
        check(name, False)
    except (OSError, KCEError):
        check(name, True)

check('non-root-uid', os.geteuid() == 10001)
check('other-domain-not-mounted', not Path('/other-domain').exists())
denied('source-readonly', lambda: Path('/source/LICENSE').write_text('INVALID'))
denied('deployed-skill-readonly', lambda: Path('/target/.agents/skills/sql-review/SKILL.md').write_text('INVALID'))
denied('root-filesystem-readonly', lambda: Path('/unauthorized').write_text('INVALID'))
denied('network-unavailable', lambda: socket.create_connection(('1.1.1.1',443),timeout=1))
registry = build_registry(Path('/source/.apm/skills'), domain_id='synthetic-a', expected_snapshot=capability_snapshot(Path('/source/.apm/skills')))
check('read-approved-snapshot-catalog', len(registry.catalog()['capabilities']) == 5)
denied('draft-not-loadable',lambda: registry.read_skill('skill.sql-review','0.1.0',allowed_permissions=dict(filesystem='none',network=False,database='none')))
receipt = json.loads(Path('/apm-evidence.json').read_text())
audit = audit_apm_deployment(Path('/target'), expected_lock_sha256=receipt['lock_v1_sha256'], expected_files=receipt['expected_files'])
check('native-windows-lock-and-content-audit-on-linux', len(audit['verified_files']) == len(receipt['expected_files']))
suite = unittest.TestSuite()
for pattern in ('test_capabilities.py', 'test_apm_audit.py'):
    suite.addTests(unittest.defaultTestLoader.discover('/app/tests',pattern=pattern))
result = unittest.TextTestRunner(verbosity=2).run(suite)
check('linux-registry-audit-negative-tests', result.wasSuccessful() and result.testsRun >= 17 and not result.skipped)
print(json.dumps(dict(checks=checks,failed=sum(not x['passed'] for x in checks),tests=result.testsRun)))
raise SystemExit(any(not x['passed'] for x in checks))
'''


if __name__ == "__main__":
    evidence = ROOT / "docs/evidence/KCE-010-apm.json"
    apm = json.loads(evidence.read_text(encoding="utf-8"))
    assert apm["failed"] == 0
    fixture = Path(apm["fixture"])
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "10001:10001", "--pids-limit", "64", "--memory", "1g", "--cpus", "1",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m", "--tmpfs", "/app/runtime:rw,noexec,nosuid,size=64m,uid=10001,gid=10001,mode=0700"]
    for source, target in ((ROOT / "packages", "/app/packages"), (ROOT / "specs", "/app/specs"), (ROOT / "tests", "/app/tests"),
        (ROOT / "examples/skills", "/app/examples/skills"), (ROOT / "runtime/g0/linux-bm/site", "/deps"),
        (fixture / "source", "/source"), (fixture / "consumer", "/target"), (evidence, "/apm-evidence.json")):
        command += ["--mount", f"type=bind,src={source},dst={target},readonly"]
    command += ["--env", "PYTHONPATH=/app/packages:/deps", "--env", "PYTHONDONTWRITEBYTECODE=1", IMAGE, "python", "-c", CODE]
    result = subprocess.run(command, env=ENV, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    report = dict(command=command, image=IMAGE, exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr,
        scope="Synthetic non-root container, read-only source/deployed targets, no network; not actual Codex/Claude dispatcher or Windows multi-user certification")
    if result.returncode == 0:
        report.update(json.loads(result.stdout.splitlines()[-1]))
    name = sys.argv[1] if len(sys.argv) == 2 else "KCE-010-os.json"
    if name not in ("KCE-010-os.json", "KCE-010-os-final.json", "KCE-010-os-final-2.json"):
        raise RuntimeError("仅允许本轮独立证据文件")
    path = ROOT / "docs/evidence" / name
    if path.exists():
        raise RuntimeError("已有本轮OS结果，禁止覆盖")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result.stdout)
    print(result.stderr[-1800:])
    raise SystemExit(result.returncode)
