"""实际周聚合挂起期间的stdio即时撤权；无P1调度/模型。"""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'docs/evidence')]
from mcp import Client, StdioServerParameters
from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.knowledge import parse_note
from kce_core.wiki import split_sections
from kce014_full_authority_import import checked
from kce014_concurrent_delete import collect_response, safe_error_response, no_old_values
from kce014_mode_wire import run_native_process
from kce014_worker_identity import bind_owned_worker


def sha(path):
    return hashlib.sha256(checked(path).read_bytes()).hexdigest()


async def main():
    evidence = ROOT / 'docs/evidence'
    source = evidence / 'KCE-014-live-weekly-safety-second-20261208.json'
    live = json.loads(source.read_text(encoding='utf-8'))
    assert live['failed'] == 0
    base = checked(Path(live['fixture']))
    assert base.parent == ROOT / 'runtime/kce012'
    barrier = base / 'runtime/week-report'
    barrier.mkdir(exist_ok=False)
    assert not (base / 'runtime/observatory.sqlite3').exists()
    store = EventStore(base / 'runtime', 'synthetic-harness', create=True)
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    store.append(dict(event_id='evt-week-seed', request_id='req-week-seed', domain='synthetic-harness',
        harness='test', event_type='knowledge.searched', asset_kind='knowledge', asset_id=None, revision=None,
        occurred_at=now.isoformat(), evidence_kind='observed', result_code='ok'))
    authority = PublicationAuthority(base / 'vault', 'synthetic-harness')
    asset = live['model_asset']
    grant = authority.lookup(asset['id'])
    assert grant and grant.revision == asset['revision'] == 1 and grant.sha256 == asset['checksum'] and grant.access_epoch == asset['access_epoch']
    _, old_body = parse_note(checked(base / 'vault' / grant.relative).read_text(encoding='utf-8'))
    forbidden = [grant.id, grant.sha256, old_body, 'KCE012_READ_PROOF']
    forbidden += [v for v in split_sections(old_body).values() if v.strip()]
    sources = list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
    sources += list((ROOT / 'migrations').glob('*.sql'))
    sources += [Path(__file__), evidence / 'kce014_weekly_worker.py', evidence / 'kce014_concurrent_delete.py',
        evidence / 'kce014_quality_model_job.py', evidence / 'kce014_quality_independent.py',
        evidence / 'g0_run.py', evidence / 'kce014_full_authority_import.py', evidence / 'kce014_mode_wire.py',
        evidence / 'kce014_worker_identity.py',
        evidence / 'kce014_worker_identity_checks.py',
        ROOT / 'scripts/kce-mcp.py', source, base / 'deployment.yaml', base / 'deployment.harness.json']
    hashes = {p.relative_to(ROOT).as_posix(): sha(p) for p in sources}
    executable_hashes = {sys.executable: sha(Path(sys.executable)), sys._base_executable: sha(Path(sys._base_executable))}
    private = base / 'runtime/week-private'
    private.mkdir(exist_ok=False)
    env = {key: '' for key in DEFAULT_INHERITED_ENV_VARS}
    env.update({key: value for key, value in os.environ.items() if key.upper() in
        {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}})
    env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', HOME=str(private), USERPROFILE=str(private),
        APPDATA=str(private / 'appdata'), LOCALAPPDATA=str(private / 'localappdata'))
    parameters = StdioServerParameters(command=sys.executable,
        args=['-I', str(ROOT / 'scripts/kce-mcp.py'), '--config', str(base / 'deployment.yaml')], env=env)
    checks, responses, active_observations, holder = {}, [], [], {}
    worker_task = None
    worker_query, worker_identity, identity_records = None, None, []
    native, ready, revoked, cli_result, frozen_snapshot, worker_receipt = None, None, None, None, None, None
    completed, released_at, error = False, None, None
    started = time.perf_counter()
    def tracked(*args, **kwargs):
        process = subprocess.Popen(*args, **kwargs)
        holder['process'] = process
        return process
    def blocked():
        process = holder.get('process')
        return (process is not None and process.poll() is None and worker_task is not None
            and worker_query is not None and worker_query.alive()
            and not worker_task.done() and not (barrier / 'release').exists())
    def collect(result):
        return collect_response(result, responses)
    try:
        async with Client(parameters, mode='legacy', read_timeout_seconds=120, cache=None) as client:
            warm = collect(await client.call_tool('kb_read', dict(id=grant.id, revision=1, section='quick')))
            checks['actual_approved_warm_read'] = warm['ok'] is True and 'KCE012_READ_PROOF' in warm['data']['content']
            assert checks['actual_approved_warm_read']
            start = (now.date() - timedelta(days=6)).isoformat() + 'T00:00:00Z'
            end = (now.date() + timedelta(days=1)).isoformat() + 'T00:00:00Z'
            actual_rows = store.read_events(start, end)
            frozen_snapshot = dict(utc_start=start, utc_end_exclusive=end, row_count=len(actual_rows),
                rows_sha256=hashlib.sha256(json.dumps(actual_rows, sort_keys=True, separators=(',', ':'),
                    ensure_ascii=False).encode('utf-8')).hexdigest())
            assert frozen_snapshot['row_count'] >= 1
            args = [sys.executable, '-I', str(evidence / 'kce014_weekly_worker.py'),
                str(base / 'deployment.yaml'), str(barrier), day]
            worker_task = asyncio.create_task(asyncio.to_thread(run_native_process, args, ROOT, env,
                timeout_seconds=60, popen_factory=tracked))
            wait_started = time.perf_counter()
            while not (barrier / 'ready.json').exists():
                if worker_task.done() or time.perf_counter() - wait_started > 20:
                    raise RuntimeError('weekly readiness incomplete')
                await asyncio.sleep(0.02)
            ready = json.loads(checked(barrier / 'ready.json').read_text(encoding='utf-8'))
            worker_query, worker_identity = bind_owned_worker(holder['process'], ready['pid'], sys._base_executable,
                cwd=ROOT, env=env, records=identity_records)
            checks['actual_week_worker_pid_and_domain'] = (worker_identity['worker_pid'] == ready['pid']
                and ready['pid'] != os.getpid() and ready['domain'] == 'synthetic-harness')
            checks['actual_week_window_and_nonempty_official_read'] = (ready['phase'] == 'after_real_week_read_before_aggregate'
                and ready['utc_start'] == (now.date() - timedelta(days=6)).isoformat() + 'T00:00:00Z'
                and ready['utc_end_exclusive'] == (now.date() + timedelta(days=1)).isoformat() + 'T00:00:00Z'
                and ready['row_count'] >= 1)
            checks['independent_actual_week_snapshot_count_and_sha'] = all(
                ready[key] == value for key, value in frozen_snapshot.items())
            checks['weekly_process_live_before_revoke'] = blocked()
            assert all(checks.values())
            revoked_at = time.perf_counter() - started
            revoked = authority.revoke(grant.id, expected_revision=1)
            checks['revocation_not_queued_on_weekly_completion'] = blocked() and revoked['state'] == 'revoked' and authority.lookup(grant.id) is None
            for section in ('quick', 'detail', 'evidence', 'full'):
                before = blocked()
                collect(await client.call_tool('kb_read', dict(id=grant.id, revision=1, section=section)))
                after = blocked()
                active_observations.append(dict(operation=section, live_before=before, live_after=after,
                    response_at=time.perf_counter() - started))
                checks['revoked_' + section + '_while_weekly_blocked'] = before and after and safe_error_response(responses[-1], ('FORBIDDEN',))
            before = blocked()
            value = collect(await client.call_tool('kb_search', dict(query='harnessprobe')))
            after = blocked()
            active_observations.append(dict(operation='search', live_before=before, live_after=after,
                response_at=time.perf_counter() - started))
            checks['revoked_search_empty_while_weekly_blocked'] = before and after and value['ok'] is True and value['data']['hits'] == [] and responses[-1]['is_error'] is False
            checks['all_post_revoke_copies_without_old_data'] = all(no_old_values(row, forbidden) for row in responses[1:])
            checks['all_response_copies_agree'] = all(r['text_structured_agree'] for r in responses)
            checks['all_five_responses_precede_weekly_release'] = len(active_observations) == 5 and blocked()
            released_at = time.perf_counter() - started
            with (barrier / 'release').open('x', encoding='utf-8') as file:
                file.write('release')
        await asyncio.wait({worker_task}, timeout=15)
        if not worker_task.done():
            raise RuntimeError('worker completion not observed')
        native = worker_task.result()
        cli_result = json.loads(native['stdout'].decode('utf-8'))
        worker_receipt = json.loads(checked(barrier / 'cli-completed.json').read_text(encoding='utf-8'))
        checks['native_cli_root_and_pipe_completed'] = (native['continue_allowed'] is True
            and native['exit_code'] == 0 and native['timed_out'] is False and native['root_reaped'] is True
            and native['pipe_eof'] is True and native['pipe_handles_retained'] is False)
        checks['real_week_cli_completed_after_release'] = (cli_result['ok'] is True
            and cli_result['data']['period'] == 'week' and cli_result['data']['total_events'] == ready['row_count']
            and native['native_pid'] == holder['process'].pid and (barrier / 'cli-completed.json').is_file())
        checks['actual_cli_completion_receipt_bound'] = (worker_receipt['pid'] == ready['pid']
            and type(worker_receipt['exit_code']) is int and worker_receipt['exit_code'] == 0
            and worker_receipt['actual_cli_arguments'] == ['report', '--config', str(base / 'deployment.yaml'),
                '--period', 'week', '--date', day])
        checks['actual_python_worker_exit_zero'] = worker_query is not None and worker_query.status() == 0
        checks['source_and_config_inputs_unchanged'] = all(sha(ROOT / name) == value for name, value in hashes.items())
        checks['runtime_executable_bytes_unchanged'] = all(sha(Path(name)) == value for name, value in executable_hashes.items())
        completed = True
    except Exception as failure:
        error = type(failure).__name__
    finally:
        if worker_task is not None and not worker_task.done():
            if not (barrier / 'release').exists():
                with (barrier / 'release').open('x', encoding='utf-8') as file:
                    file.write('release')
            await asyncio.wait({worker_task}, timeout=10)
        if worker_task is not None and worker_task.done() and native is None:
            try:
                native = worker_task.result()
            except Exception:
                pass
        native_record = None
        if native is not None:
            native_record = dict(native)
            stdout = native_record.pop('stdout')
            native_record.update(stdout=stdout.decode('utf-8', errors='replace'), stdout_sha256=hashlib.sha256(stdout).hexdigest())
        process = holder.get('process')
        checks['worker_exit_actually_observed'] = (worker_task is None or
            (process is not None and process.poll() is not None and worker_query is not None and worker_query.exited()))
        checks['worker_query_handle_closed'] = worker_query is None or worker_query.close()
        checks['execution_completed'] = completed
        with (evidence / 'KCE-014-weekly-safety-second-20261208.json').open('x', encoding='utf-8') as file:
            json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()), failure_type=error,
                fixture=str(base), ready=ready, revocation=revoked, responses=responses, active_observations=active_observations,
                revoked_at_seconds=locals().get('revoked_at'), weekly_released_at_seconds=released_at,
                worker=native_record, cli_result=cli_result, source_sha256=hashes,
                independently_frozen_week_snapshot=frozen_snapshot, actual_cli_completion_receipt=worker_receipt,
                worker_identity=worker_identity, identity_queries=identity_records,
                runtime_executable_sha256=executable_hashes,
                prior_failed_report='KCE-014-weekly-safety-20261208.json retained; Windows venv redirector has distinct launcher/worker PIDs',
                scope='实际现有P0 CLI report --period week读回后暂停，worker实际活着时同步撤权和四章节/搜索失效；'
                      '非P1治理/调度、模型、OS多账号或全A11/G2认证。'), file, ensure_ascii=False, indent=2)
        print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()), failure_type=error)))
    assert completed and all(checks.values())


if __name__ == '__main__':
    asyncio.run(main())
