"""当前千篇正式/千篇草稿的选择性密文恢复演练；无模型或远端Git。"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from kce014_full_authority_import import checked
from kce014_quality_independent import validate_benchmark
from kce014_mode_wire import run_native_process
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import build_registry, capability_snapshot
from kce_core.encrypted_backup import seal_files, unseal_files
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.reconciliation import reconcile
from kce_core.recovery import create_snapshot, restore_snapshot


def sha(path):
    return hashlib.sha256(checked(Path(path)).read_bytes()).hexdigest()


def inventory(root):
    result = {}
    for path in root.rglob('*'):
        checked(path)
        if path.is_file():
            result[path.relative_to(root).as_posix()] = sha(path)
    return result


def git_completed(observed):
    return (type(observed.get('exit_code')) is int and observed['exit_code'] == 0
            and observed.get('root_reaped') is True and observed.get('pipe_eof') is True
            and observed.get('continue_allowed') is True and observed.get('timed_out') is False
            and observed.get('failure') is None and observed.get('lifecycle_error_type') is None)


async def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    base = ROOT / 'runtime/kce013' / ('kce014-current-full-' + stamp)
    base.mkdir(exist_ok=False)
    destination = ROOT / 'docs/evidence' / ('KCE-014-full-recovery-' + stamp + '.json')
    checks, git_records, details, source_hashes = {}, [], {}, {}
    finished, failure = False, None
    total_start = time.perf_counter()
    source = ROOT / 'runtime/kce014/authority-full-eval-20261205T142339'
    vault, capabilities = source / 'vault', source / 'capabilities'
    for name in ('events', 'artifacts', 'independent-keys', 'backups', 'restore', 'empty-hooks', 'git-home'):
        (base / name).mkdir()
    env = {key: value for key, value in os.environ.items() if key.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}}
    env.update(HOME=str(base / 'git-home'), USERPROFILE=str(base / 'git-home'),
        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file',
        GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1')
    git_binary = Path(shutil.which('git'))
    assert git_binary.suffix.lower() == '.exe'

    def git(cwd, *arguments):
        cwd = checked(Path(cwd))
        assert cwd.is_relative_to(base)
        command = [str(git_binary), '--no-pager', '-c', 'user.name=KCE Synthetic Recovery',
            '-c', 'user.email=kce-recovery@example.invalid', '-c', 'commit.gpgsign=false',
            '-c', 'core.autocrlf=false', '-c', 'core.fsmonitor=false', '-c', 'credential.helper=',
            '-c', 'core.hooksPath=' + str(base / 'empty-hooks'),
            '-c', 'init.templateDir=' + str(base / 'empty-hooks'),
            '-c', 'protocol.allow=never', '-c', 'protocol.file.allow=always', *map(str, arguments)]
        observed = run_native_process(command, cwd, env, timeout_seconds=60)
        git_records.append(dict(command=command, cwd=str(cwd), exit_code=observed['exit_code'],
            native_pid=observed['native_pid'], root_reaped=observed['root_reaped'],
            pipe_eof=observed['pipe_eof'], timed_out=observed['timed_out'],
            continue_allowed=observed.get('continue_allowed'), failure=observed.get('failure'),
            lifecycle_error_type=observed.get('lifecycle_error_type'),
            stdout_sha256=hashlib.sha256(observed['stdout']).hexdigest(),
            stderr_metadata=observed['stderr_metadata']))
        if not git_completed(observed):
            raise RuntimeError('local Git failed; stop and preserve owned scene')
        return observed['stdout']

    try:
        validated = validate_benchmark(source / 'benchmark-full-snapshot-20261205.json')
        assert validated['fixture'] == source
        frozen = json.loads((source / 'frozen.json').read_text(encoding='utf-8'))
        domain = frozen['domain_id']
        assert frozen['active_count'] == frozen['publication_count'] == frozen['note_count'] == 1000
        knowledge_files = sorted(path.relative_to(vault).as_posix() for folder in
            ('wiki', 'inbox', 'memory', 'sources', 'experience', 'principles')
            for path in (vault / folder).rglob('*') if path.is_file())
        cap_files = sorted(path.relative_to(capabilities).as_posix() for path in capabilities.rglob('*') if path.is_file())
        assert len(knowledge_files) == 2000 and len(cap_files) == 200
        assert sum(name.startswith('wiki/') for name in knowledge_files) == 1000
        assert sum(name.startswith('inbox/') for name in knowledge_files) == 1000
        formal_dataset = {f'vault/{name}': sha(vault / name) for name in knowledge_files if name.startswith('wiki/')}
        assert formal_dataset == frozen['dataset']
        assert sha(source / 'seed-events.json') == frozen['seed_events_sha256']
        authority = PublicationAuthority(vault, domain)
        grants = []
        assert len(frozen['approvals']) == 1000
        with authority.read_scope() as final_paths:
            for expected in frozen['approvals'].values():
                grant = authority.lookup(expected['id'])
                assert (grant is not None and grant.domain_id == domain and grant.id == expected['id']
                    and grant.revision == expected['revision'] == 1 and grant.sha256 == expected['checksum']
                    and grant.access_epoch == expected['access_epoch']
                    and sha(vault / grant.relative) == grant.sha256
                    and formal_dataset['vault/' + grant.relative] == grant.sha256)
                grants.append(dict(id=grant.id, revision=grant.revision, checksum=grant.sha256,
                                   access_epoch=grant.access_epoch, relative=grant.relative))
                if len(grants) % 100 == 0:
                    print(json.dumps(dict(stage='current_authority_grants', count=len(grants))), flush=True)
            final_paths()
        checks['current_1000_grants_and_frozen_formal_bytes'] = len(grants) == 1000
        checks['frozen_100_seed_hash'] = True
        details['source_grants'] = grants
        old_vault, old_cap = inventory(vault), inventory(capabilities)
        assert {name.removeprefix('.knowledge/'): value for name, value in old_vault.items()
                if name.startswith('.knowledge/')} == frozen['knowledge_control_sha256']
        sources = list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
        sources += list((ROOT / 'migrations').glob('*.sql')) + [Path(__file__),
            ROOT / 'docs/evidence/kce014_mode_wire.py', ROOT / 'docs/evidence/kce014_quality_independent.py',
            ROOT / 'docs/evidence/kce014_full_authority_import.py']
        source_hashes = {p.relative_to(ROOT).as_posix(): sha(p) for p in sources}
        details['selection'] = dict(source_fixture=str(source), formal=1000, inbox_draft=1000,
            capabilities=100, capability_files=200, old_vault_files=len(old_vault),
            excluded='derived BM profiles and candidate staging; fixed policy/publication controls selected by recovery API')
        details['source_git_kind'] = 'Primary benchmark is not Git; newly created synthetic Git commits below are drill-only versions, not primary source commits'
        details['git_version'] = git(base, '--version').decode().strip()
        details['git_binary_sha256'] = sha(git_binary)
        store = EventStore(base / 'events', domain, create=True)
        seeds = json.loads((source / 'seed-events.json').read_text(encoding='utf-8'))
        assert len(seeds) == 100
        for row in seeds:
            assert store.append(row) == 'recorded'
        identifier = seeds[0]['asset_id']
        def event(number):
            return dict(event_id=f'evt-current-recovery-{number:03d}', request_id=f'req-current-recovery-{number:03d}',
                domain=domain, harness='kce', event_type='knowledge.read', asset_kind='knowledge',
                asset_id=identifier, revision='1', occurred_at=datetime.now(timezone.utc).isoformat(),
                evidence_kind='observed', result_code='ok')
        before_event = event(1)
        assert store.append(before_event) == 'recorded'
        snapshot = create_snapshot(store, 'snapshot', knowledge_root=vault, capability_root=capabilities,
                                   knowledge_files=knowledge_files, capability_files=cap_files)
        stage = base / 'events/snapshot'
        manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
        checks['snapshot_all_selected_and_consistent_101_events'] = len(manifest['files']) == 2203
        details['snapshot'] = snapshot
        details['selected_file_sha256'] = manifest['files']
        print(json.dumps(dict(stage='snapshot', files=len(manifest['files']))), flush=True)
        bundles, heads, git_expected = {}, {}, {}
        for label, category, names in (('knowledge', 'knowledge', knowledge_files), ('capability', 'capability', cap_files)):
            work = base / ('git-source-' + label)
            work.mkdir()
            for name in names:
                target = work / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as file:
                    file.write((stage / category / name).read_bytes())
            (work / '.gitattributes').write_bytes(b'* -text\n')
            expected = inventory(work)
            git(work, 'init', '--initial-branch=main')
            git(work, 'add', '--all')
            git(work, 'commit', '-m', 'Synthetic current full recovery payload')
            heads[label] = git(work, 'rev-parse', 'HEAD').decode().strip()
            object_format = git(work, 'rev-parse', '--show-object-format').decode().strip()
            assert object_format in ('sha1', 'sha256')
            git_expected[label] = {name: hashlib.new(object_format,
                b'blob ' + str(len((work / name).read_bytes())).encode() + b'\0' + (work / name).read_bytes()).hexdigest()
                for name in expected}
            bundle = base / 'artifacts' / (label + '.bundle')
            git(work, 'bundle', 'create', bundle, '--all')
            git(work, 'bundle', 'verify', bundle)
            bundles['git/' + label + '.bundle'] = bundle
        details['synthetic_git_heads'] = heads
        payload = {'snapshot/' + p.relative_to(stage).as_posix(): p for p in stage.rglob('*') if p.is_file()} | bundles
        assert len(payload) == 2206
        assert importlib.metadata.version('cryptography') == '50.0.2'
        key = base / 'independent-keys/recovery.bin'
        with key.open('xb') as file:
            file.write(os.urandom(32))
        key.chmod(0o600)
        cipher = base / 'backups/current.kceb'
        sealed = seal_files(payload, cipher, key_file=key, domain_id=domain)
        details['sealed'] = sealed
        checks['cipher_excludes_exact_key_and_whole_note'] = (key.read_bytes() not in cipher.read_bytes()
            and (vault / knowledge_files[0]).read_bytes() not in cipher.read_bytes())
        wrong = base / 'independent-keys/wrong.bin'
        with wrong.open('xb') as file:
            file.write(os.urandom(32))
        wrong.chmod(0o600)
        try:
            unseal_files(cipher, base / 'restore/wrong', key_file=wrong, domain_id=domain)
            checks['wrong_key_fails_before_plaintext'] = False
        except KCEError as error:
            checks['wrong_key_fails_before_plaintext'] = error.code == 'FORBIDDEN' and not (base / 'restore/wrong').exists()
        after_event = event(2)
        assert store.append(after_event) == 'recorded'
        incident = datetime.now(timezone.utc)
        restore_start = time.perf_counter()
        opened = unseal_files(cipher, base / 'restore/unsealed', key_file=key, domain_id=domain)
        recovered = restore_snapshot(base / 'restore/unsealed/snapshot', base / 'restore/domain',
                                     domain_id=domain, manifest_sha256=snapshot['manifest_sha256'])
        details['restored'] = recovered
        checks['authenticated_all_2206_files'] = len(opened['files']) == 2206
        restored = base / 'restore/domain'
        checks['old_controls_only_in_audit'] = recovered['approval_restored'] is False and not (restored / 'knowledge/.knowledge').exists()
        for label in ('knowledge', 'capability'):
            target = base / 'restore' / (label + '.git')
            git(base, 'clone', '--bare', base / 'restore/unsealed/git' / (label + '.bundle'), target)
            git(target, 'fsck', '--full', '--no-reflogs')
            checks[label + '_git_head'] = git(target, 'rev-parse', 'HEAD').decode().strip() == heads[label]
            tree = {}
            for row in git(target, 'ls-tree', '-r', '-z', 'HEAD').split(b'\0'):
                if row:
                    fields, name = row.split(b'\t', 1)
                    tree[name.decode('utf-8')] = fields.split()[2].decode()
            checks[label + '_all_git_blob_hashes'] = tree == git_expected[label]
        restored_store = EventStore(restored / 'events', domain)
        start, end = '2026-11-01T00:00:00Z', (incident + timedelta(days=1)).isoformat()
        recovered_events, current_events = restored_store.read_events(start, end), store.read_events(start, end)
        lost = set(row['event_id'] for row in current_events) - set(row['event_id'] for row in recovered_events)
        checks['actual_event_counts_102_to_101'] = (len(current_events) == 102 and len(recovered_events) == 101
            and lost == {after_event['event_id']} and recovered['event_integrity'] == 'ok'
            and recovered_events == [row for row in current_events if row['event_id'] != after_event['event_id']])
        latest = max(datetime.fromisoformat(row['occurred_at']) for row in recovered_events)
        assert latest == datetime.fromisoformat(before_event['occurred_at'])
        details['RPO'] = dict(seconds=(incident - latest).total_seconds(),
            latest_included_event=before_event, lost_event_ids=sorted(lost), incident_at=incident.isoformat(),
            scope='new same-domain drill DB seeded with frozen100 plus actual pre/post markers; source retained; no power-loss or long-term SLA')
        cap_snapshot = frozen['capability_snapshot']
        catalog = build_registry(restored / 'capability', domain_id=domain, expected_snapshot=cap_snapshot).catalog()
        checks['all_100_capabilities_draft_no_permissions'] = (len(catalog['capabilities']) == 100
            and capability_snapshot(restored / 'capability') == cap_snapshot
            and all(row['status'] == 'draft' and row['permissions'] == dict(filesystem='none', network=False, database='none')
                    for row in catalog['capabilities']))
        backend = BasicMemoryCLI(restored / 'knowledge', base / 'bm-restored', index_timeout_seconds=600)
        indexed = await reconcile(restored / 'knowledge', backend.index)
        checks['all_2000_markdown_inventory_preserved'] = indexed['note_count'] == 2000
        print(json.dumps(dict(stage='indexed', markdown_inventory=indexed['note_count'])), flush=True)
        count = 0
        async with backend.connect() as client:
            for name in knowledge_files:
                if name.startswith('wiki/'):
                    result = await client.read(name)
                    assert hashlib.sha256(result['content'].encode('utf-8')).hexdigest() == manifest['files']['knowledge/' + name]['sha256']
                    count += 1
                    if count % 100 == 0:
                        print(json.dumps(dict(stage='actual_formal_readback', count=count)), flush=True)
        checks['all_1000_official_bm_readbacks_exact'] = count == 1000
        try:
            PublicationAuthority(restored / 'knowledge', domain).lookup(identifier)
            checks['no_current_policy_authority_fails_closed'] = False
        except KCEError as error:
            checks['no_current_policy_authority_fails_closed'] = error.code in ('FORBIDDEN', 'UNAVAILABLE')
        lookup_called = False
        def current_restored_lookup(asset_id):
            nonlocal lookup_called
            lookup_called = True
            return PublicationAuthority(restored / 'knowledge', domain).lookup(asset_id)
        try:
            await KnowledgeAdapter(restored / 'knowledge', domain, backend, current_restored_lookup).read(identifier)
            checks['old_approval_not_usable_by_adapter'] = False
        except KCEError as error:
            checks['old_approval_not_usable_by_adapter'] = lookup_called and error.code in ('FORBIDDEN', 'UNAVAILABLE')
            details['adapter_actual_lookup_failure'] = dict(called=lookup_called, code=error.code,
                boundary='real Authority construction rejects absent current policy inside actual adapter.read lookup')
        checks['source_complete_trees_unchanged'] = inventory(vault) == old_vault and inventory(capabilities) == old_cap
        checks['source_code_unchanged'] = all(sha(ROOT / name) == digest for name, digest in source_hashes.items())
        checks['restore_all_selected_bytes_unchanged_after_index'] = all(
            sha(restored / ('audit/' + name.removeprefix('knowledge/') if name.startswith('knowledge/.knowledge/') else name))
            == row['sha256'] for name, row in manifest['files'].items())
        details['RTO_seconds'] = time.perf_counter() - restore_start
        finished = True
    except Exception as error:
        failure = dict(type=type(error).__name__, code=getattr(error, 'code', None))
        raise
    finally:
        checks['execution_completed'] = finished
        report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), source_sha256=source_hashes,
            checks=checks, failed=sum(value is not True for value in checks.values()), failure=failure,
            details=details, git_commands=git_records, elapsed_seconds=time.perf_counter() - total_start,
            scope='Current1000 formal approvals+1000 inbox drafts+100 Schema-valid draft capabilities, fixed two audit controls, '
                  'explicit same-host synthetic Git and encrypted isolated restore; old approval never activated. '
                  'No candidate-cache/full primary Git history, model, second hardware, Windows ACL, real power loss, long-term SLA or whole A17/G2 claim. '
                  'Keys/private runtime are excluded from source archives; exact-key/body absence is not a comprehensive secret scan.')
        with destination.open('x', encoding='utf-8') as file:
            json.dump(report, file, ensure_ascii=False, indent=2)
        print(json.dumps(dict(report=str(destination), failed=report['failed'], complete=finished)), flush=True)
    assert finished and not report['failed']


if __name__ == '__main__':
    asyncio.run(main())
