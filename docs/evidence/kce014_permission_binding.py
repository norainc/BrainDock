"""新副本关联原生APM输出/none声明/实际内核拒绝；不执行draft Skill。"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'docs/evidence')]
import yaml
from kce_core.adapters.apm import audit_apm_deployment
from kce014_full_authority_import import checked
from kce014_mode_wire import run_native_process
from kce014_permission_profile import none_profile

IMAGE = 'sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a'
NAME = 'kce014-permission-binding-second-20261208'


def sha(path):
    return hashlib.sha256(checked(path).read_bytes()).hexdigest()


def finished(result):
    return (result.get('continue_allowed') is True and result.get('timed_out') is False
        and result.get('root_reaped') is True and result.get('pipe_eof') is True
        and result.get('pipe_handles_retained') is False and result.get('failure') is None
        and result.get('lifecycle_error_type') is None and type(result.get('exit_code')) is int
        and result['exit_code'] == 0)


def trusted_receipt_bytes(archived, current):
    expected = '63043fc92d27bf56cd740dc29697f6280c75fc120a6c17e35cff9ff75bbe9d65'
    if hashlib.sha256(archived).hexdigest() != expected or archived != current:
        raise ValueError('APM receipt does not match trusted archive member')
    return json.loads(archived)


def main():
    evidence = ROOT / 'docs/evidence'
    base = ROOT / 'runtime/kce014/permission-binding-second-20261208'
    base.mkdir(exist_ok=False)
    destination = evidence / 'KCE-014-permission-binding-second-20261208.json'
    assert not destination.exists()
    records, checks, copies, originals, profile, completed, error = [], {}, {}, {}, None, False, None
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP',
        'USERPROFILE', 'HOME', 'APPDATA', 'LOCALAPPDATA'}}
    docker = checked(Path(shutil.which('docker')).absolute())
    prefix = [str(docker), '--host', 'npipe:////./pipe/dockerDesktopLinuxEngine']
    source_paths = list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
    source_paths += [evidence / name for name in ('kce014_permission_binding.py', 'kce014_permission_probe.py',
        'kce014_permission_profile.py', 'kce014_permission_profile_checks.py',
        'kce014_permission_trust_checks.py', 'kce014_mode_wire.py', 'kce014_full_authority_import.py')]
    sources = {p.relative_to(ROOT).as_posix(): sha(p) for p in source_paths}
    def command(arguments, timeout=60):
        result = run_native_process(prefix + arguments, ROOT, env, timeout_seconds=timeout)
        stdout = result.pop('stdout')
        records.append(dict(command=prefix + arguments, **result,
            stdout_sha256=hashlib.sha256(stdout).hexdigest(), stdout_utf8_bytes=len(stdout),
            probe_stdout=stdout.decode('utf-8', errors='replace') if arguments[0] == 'run' else None))
        if not finished(result):
            raise RuntimeError('bounded local Docker command incomplete')
        return stdout.decode('utf-8')
    try:
        frozen = json.loads((evidence / 'KCE-010-input-snapshot.json').read_text(encoding='utf-8'))
        checks['final_kce010_archive_trust_sha'] = (frozen['archive'] == 'KCE-010-input-source.zip' and frozen['source_sha'] ==
            'bc68c3aa9245a48031aa842a21ad994e09d3f7899ddee5514248ff77bd4b4274'
            and sha(evidence / 'KCE-010-input-source.zip') == frozen['source_sha'])
        assert checks['final_kce010_archive_trust_sha']
        apm_path = evidence / 'KCE-010-apm.json'
        with zipfile.ZipFile(evidence / 'KCE-010-input-source.zip') as trusted:
            archived_receipt = trusted.read('docs/evidence/KCE-010-apm.json')
        receipt = trusted_receipt_bytes(archived_receipt, checked(apm_path).read_bytes())
        originals[str(apm_path)] = hashlib.sha256(archived_receipt).hexdigest()
        checks['actual_receipt_bytes_bound_to_trusted_archive_member'] = True
        assert receipt['failed'] == 0 and receipt['apm_version'] == '0.39.1'
        fixture = checked(Path(receipt['fixture']))
        assert fixture.parent == ROOT / 'runtime/kce010'
        consumer = checked(Path(receipt['client_consumer']))
        assert consumer == fixture / 'consumer'
        audit = audit_apm_deployment(consumer, expected_lock_sha256=receipt['lock_v1_sha256'],
            expected_files=receipt['expected_files'])
        checks['same_actual_native_lock_and_full_target_audit'] = len(audit['verified_files']) == len(receipt['expected_files'])
        origins = {'package': fixture / 'source/.apm/skills/sql-review',
            'target-codex': consumer / '.agents/skills/sql-review',
            'target-claude': consumer / '.claude/skills/sql-review'}
        for label, folder in origins.items():
            (base / label / 'sql-review').mkdir(parents=True)
            for filename in ('SKILL.md', 'capability.yaml'):
                path = checked(folder / filename)
                key = ('.apm/skills/sql-review/' + filename if label == 'package' else
                    ('.agents/' if label == 'target-codex' else '.claude/') + 'skills/sql-review/' + filename)
                wanted = (receipt['source_files'] if label == 'package' else receipt['expected_files'])[key]
                assert sha(path) == wanted
                originals[str(path)] = wanted
                target = base / label / 'sql-review' / filename
                with target.open('xb') as file:
                    file.write(path.read_bytes())
                copies[str(target)] = wanted
        metadata = yaml.safe_load((base / 'package/sql-review/capability.yaml').read_text(encoding='utf-8'))
        flags = none_profile(metadata['permissions'])
        assert metadata['status'] == 'draft'
        profile = dict(id=metadata['id'], version=str(metadata['version']), permissions=metadata['permissions'],
            body_sha256=metadata['content_sha256'], manifest_sha256=sha(base / 'package/sql-review/capability.yaml'),
            scope='none user-storage/network/database access; readonly control-plane files; no Skill execution')
        with (base / 'profile.json').open('x', encoding='utf-8') as file:
            json.dump(profile, file, ensure_ascii=False, indent=2)
        copies[str(base / 'profile.json')] = sha(base / 'profile.json')
        assert command(['ps', '--all', '--filter', 'name=^/' + NAME + '$', '--format', '{{.ID}}']).strip() == ''
        checks['fixed_existing_image_no_pull'] = json.loads(command(['image', 'inspect', IMAGE]))[0]['Id'] == IMAGE
        server = json.loads(command(['version', '--format', '{{json .Server}}']))
        server_version = {key: server.get(key) for key in ('Version', 'ApiVersion', 'Os', 'Arch', 'KernelVersion')}
        checks['actual_local_linux_engine'] = server['Os'] == 'linux'
        args = ['run', '--name', NAME, '--pull', 'never', '--label', 'kce.work=KCE-014',
            '--label', 'kce.probe.sha256=' + sha(evidence / 'kce014_permission_probe.py'), *flags,
            '--pids-limit', '64', '--memory', '1g', '--cpus', '1']
        for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'):
            args += ['--env', key + '=']
        args += ['--env', 'HOME=/nonexistent', '--env', 'PYTHONDONTWRITEBYTECODE=1', '--env', 'PYTHONUTF8=1']
        mounts = [(base / label, '/' + label) for label in origins]
        mounts += [(ROOT / 'packages', '/app/packages'), (ROOT / 'specs', '/app/specs'),
            (ROOT / 'runtime/g0/linux-bm/site', '/deps'), (evidence / 'kce014_permission_probe.py', '/probe.py'),
            (base / 'profile.json', '/profile.json')]
        for path, target in mounts:
            checked(path)
            args += ['--mount', 'type=bind,src=' + str(path) + ',dst=' + target + ',readonly']
        args += [IMAGE, 'python', '-I', '-B', '/probe.py']
        child = json.loads(command(args, timeout=90))
        checks['actual_all_child_checks'] = child['failed'] == 0 and all(child['checks'].values())
        checks['no_draft_skill_or_model_execution'] = child['skill_executed'] is False and child['model_executed'] is False
        inspected = json.loads(command(['container', 'inspect', NAME]))[0]
        checks['actual_stopped_zero_and_retained'] = inspected['State']['Running'] is False and inspected['State']['ExitCode'] == 0
        host, config = inspected['HostConfig'], inspected['Config']
        checks['effective_none_profile'] = (host['NetworkMode'] == 'none' and host['ReadonlyRootfs'] is True
            and host['CapDrop'] == ['ALL'] and 'no-new-privileges' in host['SecurityOpt']
            and config['User'] == '10001:10001' and inspected['Image'] == IMAGE)
        checks['only_expected_readonly_new_copy_mounts'] = (len(inspected['Mounts']) == len(mounts)
            and {m['Destination'] for m in inspected['Mounts']} == {target for _, target in mounts}
            and all(m['RW'] is False for m in inspected['Mounts']))
        checks['original_and_all_new_copy_bytes_unchanged'] = all(sha(Path(path)) == value for path, value in (originals | copies).items())
        checks['all_probe_source_inputs_unchanged'] = all(sha(ROOT / name) == value for name, value in sources.items())
        completed = True
    except Exception as failure:
        error = type(failure).__name__
    finally:
        checks['execution_completed'] = completed
        with destination.open('x', encoding='utf-8') as file:
            json.dump(dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), checks=checks,
                failed=sum(v is not True for v in checks.values()), failure_type=error, profile=profile,
                original_sha256=originals, copied_sha256=copies, source_sha256=sources, commands=records,
                child=locals().get('child'), container_name=NAME,
                server_version=locals().get('server_version'),
                prior_failed_report='KCE-014-permission-binding-20261208.json; first source ZIP retained; inspected stopped exit1',
                container_retention='observed stopped and retained' if isinstance(locals().get('inspected'), dict)
                    else 'unknown; inspect exact named container before retry', docker_binary_sha256=sha(docker),
                scope='具体已分发draft/none文件逐字新副本、声明→none测试profile→实际拒绝关联；'
                      '原现场不挂载，draft仍不加载、不执行正文/模型，不升级stable。'
                      '非获准stable执行、真实Harness dispatcher/Windows多用户/完整A08或G1/G2。'),
                file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()), failure_type=error)))
    return completed and all(checks.values())


if __name__ == '__main__':
    try:
        ok = main()
    except Exception:
        print('permission probe preflight failed; no raw error', file=sys.stderr)
        ok = False
    sys.exit(0 if ok else 1)
