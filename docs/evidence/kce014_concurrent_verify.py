"""独立复核保留的首次并发回执；不重启服务、不改原始Fail。"""
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / 'docs/evidence'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    source = EVIDENCE / 'KCE-014-concurrent-revoke-live-20261207T114252.json'
    report = json.loads(source.read_text(encoding='utf-8'))
    checks = {}
    checks['original_failure_retained_and_explained'] = (report['failed'] == 1
        and {k for k, v in report['checks'].items() if v is not True} == {'inflight_read_refuses_stale_data'})
    checks['all_actual_source_hashes_current'] = all(sha(ROOT / k) == v for k, v in report['source_sha256'].items())
    rows = report['responses']
    checks['seven_responses_and_two_equal_copies'] = len(rows) == 7 and all(
        json.loads(r['text']) == r['structured'] and r['parse_error'] is None
        and r['content_types'] == ['text'] for r in rows)
    warm = rows[0]['structured']['data']
    checks['warm_exact_grant'] = rows[0]['is_error'] is False and warm['id'] == report['approved']['id'] \
        and warm['checksum'] == report['approved']['checksum'] and warm['revision'] == 1
    for index, row in enumerate(rows[1:6], start=1):
        value = row['structured']
        expected_code = 'CONFLICT' if index == 1 else 'FORBIDDEN'
        expected_message = '受信读取检查失败' if index == 1 else '请求未完成；不自动重试写入'
        checks[f'error_envelope_{index}'] = (row['is_error'] is True
            and set(value) == {'request_id', 'ok', 'error', 'untrusted_data'}
            and value['ok'] is False and value['untrusted_data'] is True
            and re.fullmatch(r'req-[0-9a-f]{32}', value['request_id']) is not None
            and value['error'] == dict(code=expected_code, message=expected_message))
    checks['empty_success_search'] = rows[-1]['is_error'] is False and rows[-1]['structured']['ok'] is True \
        and rows[-1]['structured']['data']['hits'] == []
    forbidden = ('KCE012_READ_PROOF', warm['content'], warm['id'], warm['checksum'])
    checks['all_post_revoke_text_and_structured_without_old_data'] = all(
        token not in output for r in rows[1:] for token in forbidden
        for output in (r['text'], json.dumps(r['structured'], ensure_ascii=False)))
    barrier = Path(report['fixture']) / 'runtime/concurrent-read'
    ready = json.loads((barrier / 'read-ready.json').read_text(encoding='utf-8'))
    checks['real_bm_barrier_and_release'] = ready == dict(phase='after_actual_public_bm_read',
        content_sha256=warm['checksum']) and (barrier / 'release').read_text(encoding='utf-8') == 'release'
    checks['distinct_process_and_completed_request'] = report['server']['pid'] != report['parent_pid'] \
        and report['checks']['execution_completed'] is True and report['checks']['pending_task_exit_observed'] is True
    # 归档实际执行源；不包含runtime、知识正文、密钥或凭据。
    archive = EVIDENCE / 'KCE-014-concurrent-original-source-20261207.zip'
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_STORED) as output:
        for name in report['source_sha256']:
            output.write(ROOT / name, name)
        output.writestr('input-manifest.json', json.dumps(report['source_sha256'], sort_keys=True))
    destination = EVIDENCE / 'KCE-014-concurrent-verified-20261207.json'
    with destination.open('x', encoding='utf-8') as output:
        json.dump(dict(raw_report_sha256=sha(source), raw_failed=report['failed'], checks=checks,
            failed=sum(v is not True for v in checks.values()), source_archive_sha256=sha(archive),
            correction='首次判定器只接受_call的通用文案，漏了call读取作用域退出检查的固定文案；原始Fail不变。',
            scope='原始同机跨进程实际撤权竞态复核；不声称删除/新版/周治理、模型或OS认证。'),
            output, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
