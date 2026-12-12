"""只读冻结合成恢复样本的有限规则扫描，不触碰key/credential/DB/Git。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from kce014_secret_shape_scan import scan, VERSION, MAX_BYTES
from kce014_secret_shape_checks import main as canary_checks
from kce014_full_authority_import import checked


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def input_hashes(selected):
    return {digest(name.encode('utf-8')): record['sha256'] for name, record in selected.items()}


def bounded(path):
    checked(path)
    with path.open('rb') as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('file budget exceeded')
    return raw


def main():
    evidence = ROOT / 'docs/evidence'
    report_path = evidence / 'KCE-014-full-recovery-20261207T111857Z.json'
    raw_report = bounded(report_path)
    assert digest(raw_report) == '415cd1db83fc82b7817d1ffd3ae0d72ef46e4c8b4879edb7a47622277cf41444'
    frozen = json.loads(raw_report)
    assert frozen['failed'] == 0
    root = checked(Path(frozen['fixture']) / 'restore/domain')
    assert root.is_relative_to(ROOT / 'runtime/kce013')
    selected = {}
    for name, record in frozen['details']['selected_file_sha256'].items():
        relative = PurePosixPath(name)
        assert relative.as_posix() == name and not relative.is_absolute() and '..' not in relative.parts
        if (name.startswith(('knowledge/wiki/', 'knowledge/inbox/', 'capability/'))
                and relative.suffix in {'.md', '.yaml'} and '.knowledge' not in relative.parts):
            selected[name] = record
    assert len(selected) == 2200 and len(selected) <= 4096
    assert sum(r['size'] for r in selected.values()) <= 128 * 1024 * 1024
    assert all(type(r['size']) is int and 0 <= r['size'] <= MAX_BYTES for r in selected.values())
    destination = evidence / 'KCE-014-secret-shapes-20261208.json'
    assert not destination.exists()
    source_names = ['kce014_secret_shape_run.py', 'kce014_secret_shape_scan.py',
        'kce014_secret_shape_checks.py', 'kce014_secret_shape_reporting_checks.py',
        'kce014_full_authority_import.py']
    source_hashes = {name: digest(bounded(evidence / name)) for name in source_names}
    checks, matches, count, size, completed, error = {}, [], 0, 0, False, None
    started = time.perf_counter()
    try:
        canary_checks()
        checks['nine_canaries_benign_utf8_budget_and_redaction'] = True
        for name, record in selected.items():
            raw = bounded(root / name)
            assert len(raw) == record['size'] and digest(raw) == record['sha256']
            findings = scan(raw)
            if findings:
                matches.append(dict(path_sha256=digest(name.encode('utf-8')), rules=findings))
            count += 1
            size += len(raw)
        checks['all_selected_files_scanned'] = count == 2200
        checks['no_selected_rule_matches'] = not matches
        checks['all_input_bytes_unchanged'] = all(digest(bounded(root / name)) == record['sha256'] for name, record in selected.items())
        checks['all_rule_and_driver_sources_unchanged'] = all(digest(bounded(evidence / name)) == value for name, value in source_hashes.items())
        checks['frozen_input_report_unchanged'] = digest(bounded(report_path)) == digest(raw_report)
        completed = True
    except Exception as failure:
        error = type(failure).__name__  # 不保留下层异常文字/路径/原文。
    finally:
        checks['execution_completed'] = completed
        with destination.open('x', encoding='utf-8') as file:
            json.dump(dict(verified_at=datetime.now(timezone.utc).isoformat(), version=VERSION,
                checks=checks, failed=sum(v is not True for v in checks.values()), failure_type=error,
                scanned_files=count, scanned_bytes=size, selected_input_sha256=input_hashes(selected),
                frozen_report_sha256=digest(raw_report), source_sha256=source_hashes, matches=matches,
                elapsed_seconds=time.perf_counter() - started,
                scope='仅2200冻结合成Markdown/YAML及8类已知形状/9canaries；排除controls/DB/Git/key/credentials。'
                      '非全面secret scan、熵/DLP、生产门禁/历史清理、真实模型出口或A10/G2认证。'),
                file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(scanned_files=count, scanned_bytes=size, matched_files=len(matches), failed=sum(v is not True for v in checks.values()))))
    return completed and all(checks.values())


def entrypoint():
    try:
        if main():
            return 0
    except Exception:
        pass  # 读取前置/写报告失败也不得由traceback泄漏下层路径或正文。
    print('scan failed; sanitized report may be unavailable', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(entrypoint())
