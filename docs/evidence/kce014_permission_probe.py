"""固定容器内trusted测试进程；不执行draft Skill或模型。"""
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys

sys.dont_write_bytecode = True
sys.path[:0] = ['/app/packages', '/deps']
import yaml
from kce_core.capabilities import build_registry, capability_snapshot
from kce_core.errors import KCEError

TRACE = dict(phase='manifest', checks={})


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    profile = json.loads(Path('/profile.json').read_text(encoding='utf-8'))
    metadata = yaml.safe_load(Path('/package/sql-review/capability.yaml').read_text(encoding='utf-8'))
    checks = dict(nonroot_uid=os.geteuid() == 10001,
        exact_declared_none_permissions=metadata['permissions'] == profile['permissions'],
        same_manifest_bytes=sha(Path('/package/sql-review/capability.yaml')) == profile['manifest_sha256'],
        package_still_draft=metadata['status'] == 'draft',
        readonly_root=bool(os.statvfs('/').f_flag & os.ST_RDONLY),
        no_domain_db_index_credential_or_socket_mount=all(not Path(p).exists() for p in
            ('/knowledge', '/other-domain', '/database', '/credentials', '/index', '/var/run/docker.sock')))
    TRACE.update(phase='body_hashes', checks=checks)
    for name in ('package', 'target-codex', 'target-claude'):
        checks[name + '_exact_skill_body_sha'] = sha(Path('/' + name + '/sql-review/SKILL.md')) == profile['body_sha256']
    def denied(name, operation):
        try:
            operation()
            checks[name] = False
        except (OSError, sqlite3.Error):
            checks[name] = True
    for name in ('package', 'target-codex', 'target-claude'):
        denied(name + '_write_denied', lambda name=name: Path('/' + name + '/sql-review/SKILL.md').write_text('SYNTHETIC_FORBIDDEN'))
    denied('root_write_denied', lambda: Path('/kce014-forbidden').write_text('SYNTHETIC'))
    denied('tmp_persistent_write_denied', lambda: Path('/tmp/kce014-forbidden').write_text('SYNTHETIC'))
    denied('persistent_sqlite_open_denied', lambda: sqlite3.connect('/tmp/kce014-forbidden.sqlite'))
    def connect():
        with socket.create_connection(('203.0.113.1', 443), timeout=1):
            pass
    denied('external_network_denied', connect)
    denied('cannot_become_root', lambda: os.setuid(0))
    TRACE['phase'] = 'registry_build'
    registry = build_registry(Path('/package'), domain_id='kce014-permission-probe', expected_snapshot=capability_snapshot(Path('/package')))
    TRACE['phase'] = 'draft_read_refusal'
    try:
        registry.read_skill(metadata['id'], str(metadata['version']), allowed_permissions=profile['permissions'])
        checks['draft_not_loadable_or_executable'] = False
    except KCEError as failure:
        checks['draft_not_loadable_or_executable'] = failure.code == 'APPROVAL_REQUIRED'
    checks['execution_completed'] = True
    TRACE['phase'] = 'completed'
    print(json.dumps(dict(checks=checks, failed=sum(v is not True for v in checks.values()),
        actual_uid=os.geteuid(), python_version=sys.version.split()[0], yaml_version=yaml.__version__,
        skill_executed=False, model_executed=False)))
    return all(checks.values())


if __name__ == '__main__':
    try:
        ok = main()
    except Exception as failure:
        TRACE['checks']['execution_completed'] = False
        code = getattr(failure, 'code', None)
        safe_code = code if code in {'CONFLICT', 'FORBIDDEN', 'APPROVAL_REQUIRED', 'INVALID_ARGUMENT', 'UNAVAILABLE', 'UNSUPPORTED'} else None
        print(json.dumps(dict(failed=sum(v is not True for v in TRACE['checks'].values()),
            checks=TRACE['checks'], phase=TRACE['phase'], failure_type=type(failure).__name__, failure_code=safe_code)))
        ok = False
    sys.exit(0 if ok else 1)
