"""主agent独立核对删除或新版竞态原始双输出和现场；无服务启动。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
from kce_core.publication.authority import PublicationAuthority


def sha(path):
    assert not path.is_symlink()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', required=True)
    parser.add_argument('--kind', choices=['delete', 'version'], required=True)
    args = parser.parse_args()
    assert Path(args.report).name == args.report
    evidence = ROOT / 'docs/evidence'
    source = evidence / args.report
    report = json.loads(source.read_text(encoding='utf-8'))
    fixture = Path(report['fixture'])
    assert fixture.parent == ROOT / 'runtime/kce012'
    authority = PublicationAuthority(fixture / 'vault', 'synthetic-harness')
    rows = report['responses']
    checks = dict(original_completed=report['failed'] == 0 and report['checks']['execution_completed'] is True,
        sources_still_match=all(sha(ROOT / k) == v for k, v in report['source_sha256'].items()))
    checks['all_output_copies_agree'] = all(json.loads(r['text']) == r['structured']
        and r['content_types'] == ['text'] and r['parse_error'] is None for r in rows)
    warm = rows[0]['structured']['data']
    checks['warm_actual_approved_data'] = (rows[0]['is_error'] is False and rows[0]['structured']['ok'] is True
        and warm['id'] == report['approved']['id'] and warm['checksum'] == report['approved']['checksum']
        and warm['revision'] == 1 and 'KCE012_READ_PROOF' in warm['content'])
    race = rows[1]
    value = race['structured']
    checks['inflight_exact_safe_conflict'] = (race['is_error'] is True and value['ok'] is False
        and value['untrusted_data'] is True
        and set(value) == {'ok', 'error', 'request_id', 'untrusted_data'}
        and re.fullmatch(r'req-[0-9a-f]{32}', value['request_id']) is not None
        and value['error'] == {'code': 'CONFLICT', 'message': '受信读取检查失败'})
    checks['all_post_outputs_without_old_body_or_hash'] = all(token not in output
        for r in rows[1:] for token in ('KCE012_READ_PROOF', warm['content'], warm['checksum'])
        for output in (r['text'], json.dumps(r['structured'], ensure_ascii=False)))
    barrier = fixture / 'runtime/concurrent-read'
    ready = json.loads((barrier / 'read-ready.json').read_text(encoding='utf-8'))
    checks['barrier_actual_bm_sha_and_release'] = (ready == dict(phase='after_actual_public_bm_read',
        content_sha256=warm['checksum']) and (barrier / 'release').read_text() == 'release'
        and report['parent_pid'] != report['server']['pid'] and report['checks']['pending_task_exit_observed'] is True)
    if args.kind == 'delete':
        state = authority.status(warm['id'])
        before, after = report['history_before'], report['history_after']
        added = set(after) - set(before)
        checks['tombstone_and_retained_exact_history'] = (state['state'] == 'deleted'
            and authority.lookup(warm['id']) is None and len(added) == 1
            and all(after.get(k) == v for k, v in before.items())
            and after[next(iter(added))] == warm['checksum']
            and all(sha(fixture / 'vault/.knowledge/history' / k) == v for k, v in after.items())
            and not (fixture / 'vault' / state['relative']).exists())
        checks['four_read_refusals_and_empty_search'] = (len(rows) == 7
            and all(r['is_error'] is True and r['structured']['ok'] is False
                and r['structured']['error'] == {'code': 'FORBIDDEN', 'message': '请求未完成；不自动重试写入'}
                and set(r['structured']) == {'ok', 'error', 'request_id', 'untrusted_data'} for r in rows[2:6])
            and rows[-1]['is_error'] is False and rows[-1]['structured']['ok'] is True
            and rows[-1]['structured']['data']['hits'] == [])
    else:
        grant = authority.lookup(warm['id'])
        checks['current_real_grant_is_v2'] = (grant is not None and grant.revision == 2
            and grant.sha256 == report['candidate']['sha256'] and grant.sha256 != warm['checksum'])
        checks['explicit_old_version_refused'] = (len(rows) == 8 and rows[2]['is_error'] is True
            and rows[2]['structured']['ok'] is False and rows[2]['structured']['error']['code'] == 'CONFLICT')
        checks['four_current_sections_and_search_v2'] = (all(r['is_error'] is False
            and r['structured']['ok'] is True and r['structured']['data']['revision'] == 2
            and r['structured']['data']['id'] == warm['id']
            and r['structured']['data']['checksum'] == grant.sha256 for r in rows[3:7])
            and rows[-1]['structured']['data']['hits'][0]['revision'] == 2
            and rows[-1]['structured']['data']['hits'][0]['checksum'] == grant.sha256
            and 'KCE014_VERSION_TWO_PROOF' in rows[3]['structured']['data']['content'])
    archive = evidence / ('KCE-014-concurrent-' + args.kind + '-source-20261207.zip')
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_STORED) as output:
        for name in report['source_sha256']:
            output.write(ROOT / name, name)
        output.write(Path(__file__), Path(__file__).relative_to(ROOT).as_posix())
        output.writestr('input-manifest.json', json.dumps(report['source_sha256'], sort_keys=True))
    destination = evidence / ('KCE-014-concurrent-' + args.kind + '-verified-20261207.json')
    with destination.open('x', encoding='utf-8') as output:
        json.dump(dict(verified_at=datetime.now(timezone.utc).isoformat(), raw_report_sha256=sha(source),
            checks=checks, failed=sum(v is not True for v in checks.values()), source_archive_sha256=sha(archive),
            scope='同机合成跨进程实际竞态独立核验；非模型、OS身份或周任务/G2认证。'),
            output, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=destination.name, checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
