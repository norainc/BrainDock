"""新合成现场实际跨进程删除竞态；原撤权脚本与失败回执保留。"""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from mcp import Client, StdioServerParameters
from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS
from kce014_full_authority_import import checked
from kce014_quality_model_job import strict_json
from kce_core.publication.authority import PublicationAuthority


def sha(path):
    return hashlib.sha256(checked(Path(path)).read_bytes()).hexdigest()


def collect_response(result, responses):
    text = ''.join(block.text for block in result.content if block.type == 'text')
    row = dict(is_error=result.is_error, structured=result.structured_content, text=text,
               content_types=[block.type for block in result.content], text_structured_agree=False,
               parse_error=None)
    responses.append(row)  # 先保存原始信封，解析失败也不能丢掉潜在泄漏片段。
    try:
        parsed = strict_json(text)
        value = result.structured_content
        if not isinstance(value, dict) or any(kind != 'text' for kind in row['content_types']):
            raise ValueError('unexpected response shape')
        row['text_structured_agree'] = parsed == value
        if not row['text_structured_agree']:
            raise ValueError('output copies differ')
        return value
    except (ValueError, TypeError) as error:
        row['parse_error'] = type(error).__name__
        raise ValueError('invalid response retained in report') from None


def safe_error_response(row, allowed_codes, *, scope_exit=False):
    value = row['structured']
    return (row['is_error'] is True and row['text_structured_agree'] is True
        and isinstance(value, dict) and set(value) == {'request_id', 'ok', 'error', 'untrusted_data'}
        and value['ok'] is False and value['untrusted_data'] is True
        and isinstance(value.get('request_id'), str) and re.fullmatch(r'req-[0-9a-f]{32}', value['request_id']) is not None
        and isinstance(value.get('error'), dict) and set(value['error']) == {'code', 'message'}
        and value['error'].get('code') in allowed_codes
        and value['error'].get('message') in (('请求未完成；不自动重试写入', '受信读取检查失败') if scope_exit else ('请求未完成；不自动重试写入',)))


def no_old_values(row, forbidden):
    return all(marker not in encoded for marker in forbidden
               for encoded in (json.dumps(row['structured']), row['text']))


async def finish_pending(pending, barrier, records):
    if pending is None or pending.done():
        return
    if not (barrier / 'release').exists():
        with (barrier / 'release').open('x', encoding='utf-8') as file:
            file.write('release')
    done, _ = await asyncio.wait({pending}, timeout=5)
    cancelled = not bool(done)
    if cancelled:
        pending.cancel()
        done, _ = await asyncio.wait({pending}, timeout=5)
    records.append(dict(cancel_requested=cancelled, task_exit_observed=pending.done()))
    if pending.done() and not pending.cancelled():
        pending.exception()  # 收割异常，不把已发取消当作已结束。


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-report', required=True)
    args = parser.parse_args()
    assert args.source_report.startswith('KCE-014-live-concurrency-') and Path(args.source_report).name == args.source_report
    source = checked(ROOT / 'docs/evidence' / args.source_report)
    live = strict_json(source.read_text(encoding='utf-8'))
    assert live['failed'] == 0
    base = checked(Path(live['fixture']))
    assert base.parent == ROOT / 'runtime/kce012'
    barrier = base / 'runtime/concurrent-read'
    barrier.mkdir(exist_ok=False)
    destination = ROOT / 'docs/evidence' / ('KCE-014-concurrent-delete-' + base.name + '.json')
    assert not destination.exists()
    authority = PublicationAuthority(base / 'vault', 'synthetic-harness')
    approved = live['model_asset']
    grant = authority.lookup(approved['id'])
    assert grant and grant.revision == 1 and grant.sha256 == approved['checksum']
    history_root = base / 'vault/.knowledge/history'
    def history_snapshot():
        return {p.name: sha(p) for p in history_root.glob('*.md')}
    history_before = history_snapshot()
    history_after = None
    sources = list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
    sources += [Path(__file__), ROOT / 'docs/evidence/kce014_concurrent_server.py', ROOT / 'scripts/kce-mcp.py', source]
    hashes = {path.relative_to(ROOT).as_posix(): sha(path) for path in sources}
    checks, responses, completed = {}, [], False
    private_home = base / 'runtime/concurrent-private-home'
    private_home.mkdir(exist_ok=False)
    environment = {key: '' for key in DEFAULT_INHERITED_ENV_VARS}
    environment.update({key: value for key, value in os.environ.items() if key.upper() in
        {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}})
    environment.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', HOME=str(private_home),
        USERPROFILE=str(private_home), APPDATA=str(private_home / 'appdata'), LOCALAPPDATA=str(private_home / 'localappdata'))
    parameters = StdioServerParameters(command=sys.executable,
        args=['-I', str(ROOT / 'docs/evidence/kce014_concurrent_server.py'),
              str(base / 'deployment.yaml'), str(barrier), grant.relative],
        env=environment)
    start, pending, revoked = time.perf_counter(), None, None
    cleanup_records = []
    def payload(result):
        return collect_response(result, responses)
    try:
        async with Client(parameters, mode='legacy', read_timeout_seconds=120, cache=None) as client:
            try:
                warm = payload(await client.call_tool('kb_read', dict(id=grant.id, revision=1, section='quick')))
                checks['warm_actual_read'] = warm['ok'] is True and 'KCE012_READ_PROOF' in warm['data']['content']
                assert checks['warm_actual_read']
                (barrier / 'arm').write_text('arm', encoding='utf-8')
                pending = asyncio.create_task(client.call_tool('kb_read', dict(id=grant.id, revision=1, section='quick')))
                wait_start = time.perf_counter()
                while not (barrier / 'read-ready.json').exists():
                    if pending.done():
                        payload(pending.result())
                        raise RuntimeError('read ended before actual BM barrier')
                    if time.perf_counter() - wait_start > 30:
                        raise RuntimeError('actual read barrier not reached')
                    await asyncio.sleep(0.02)
                ready = strict_json((barrier / 'read-ready.json').read_text(encoding='utf-8'))
                checks['actual_inflight_bm_body_matches_grant'] = ready['content_sha256'] == grant.sha256
                assert checks['actual_inflight_bm_body_matches_grant']
                revoked_at = time.perf_counter()
                revoked = authority.revoke(grant.id, expected_revision=1, delete=True)
                with (barrier / 'release').open('x', encoding='utf-8') as file:
                    file.write('release')
                raced = payload(await asyncio.wait_for(pending, timeout=30))
                checks['inflight_read_refuses_stale_data'] = safe_error_response(responses[-1], ('CONFLICT', 'FORBIDDEN'), scope_exit=True)
                checks['both_error_outputs_have_no_old_body'] = all('KCE012_READ_PROOF' not in value
                    for value in (json.dumps(responses[-1]['structured']), responses[-1]['text']))
                checks['real_revocation_still_current'] = authority.lookup(grant.id) is None
                history_after = history_snapshot()
                added = set(history_after) - set(history_before)
                checks['deleted_body_retained_in_history'] = (len(added) == 1
                    and all(history_after.get(name) == digest for name, digest in history_before.items())
                    and history_after[next(iter(added))] == grant.sha256)
                checks['deleted_tombstone_and_body_quarantined'] = (revoked['state'] == 'deleted' and authority.status(grant.id)['state'] == 'deleted' and not (base / 'vault' / grant.relative).exists())
                for section in ('quick', 'detail', 'evidence', 'full'):
                    value = payload(await client.call_tool('kb_read', dict(id=grant.id, revision=1, section=section)))
                    checks['revoked_' + section] = safe_error_response(responses[-1], ('FORBIDDEN',))
                value = payload(await client.call_tool('kb_search', dict(query='harnessprobe')))
                checks['revoked_search_no_stale_hit'] = value['ok'] is True and value['data']['hits'] == []
                checks['search_is_not_error'] = responses[-1]['is_error'] is False
                forbidden = ('KCE012_READ_PROOF', warm['data']['content'], grant.id, grant.sha256)
                checks['all_post_revoke_outputs_have_no_old_data'] = all(no_old_values(row, forbidden) for row in responses[1:])
                checks['source_and_hook_unchanged'] = all(sha(ROOT / name) == digest for name, digest in hashes.items())
                checks['all_text_and_structured_outputs_agree'] = all(row['text_structured_agree'] for row in responses)
                completed = True
                elapsed_revoke = time.perf_counter() - revoked_at
            finally:
                await finish_pending(pending, barrier, cleanup_records)
    finally:
        await finish_pending(pending, barrier, cleanup_records)
        checks['pending_task_exit_observed'] = pending is None or pending.done()
        checks['execution_completed'] = completed
        server = None
        try:
            server = strict_json((barrier / 'server-started.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        checks['distinct_stdio_gateway_process'] = (isinstance(server, dict)
            and type(server.get('pid')) is int and server['pid'] != os.getpid())
        report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base),
            parent_pid=os.getpid(), server=server,
            pending_cleanup=cleanup_records,
            approved=approved, revocation=revoked, checks=checks,
            history_before=history_before, history_after=history_after,
            failed=sum(value is not True for value in checks.values()), responses=responses,
            source_sha256=hashes, elapsed_seconds=time.perf_counter() - start,
            revoke_through_followups_seconds=elapsed_revoke if completed else None,
            scope='Actual separate stdio gateway process paused after official BM read; administrative revocation before return. '
                  'Synthetic same-user test, no model or OS identity/second hardware certification. '
                  'Only deletion race, old body moved to retained private history; new revision/weekly governance not inferred.')
        with destination.open('x', encoding='utf-8') as file:
            json.dump(report, file, ensure_ascii=False, indent=2)
        print(json.dumps(dict(report=str(destination), checks=len(checks), failed=report['failed'])), flush=True)
    assert completed and not report['failed']


if __name__ == '__main__':
    asyncio.run(main())
