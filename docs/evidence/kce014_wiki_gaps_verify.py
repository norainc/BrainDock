"""只读独立复核A05实测；不重新调用MCP/BM或改现场。"""
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
from kce_core.knowledge import parse_note
from kce_core.publication.authority import PublicationAuthority
from kce_core.wiki import split_sections


def sha(path):
    assert not path.is_symlink() and not path.is_junction()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    evidence = ROOT / 'docs/evidence'
    source = evidence / 'KCE-014-wiki-gaps-live-20261207T115921.json'
    report = json.loads(source.read_text(encoding='utf-8'))
    base = Path(report['fixture'])
    assert base.parent == ROOT / 'runtime/kce012'
    rows = report['responses']
    authority = PublicationAuthority(base / 'vault', 'synthetic-harness')
    approval = report['cold_approval']
    grant = authority.lookup(approval['id'])
    raw = (base / 'vault/wiki/cold-gap.md').read_bytes()
    meta, body = parse_note(raw.decode('utf-8'))
    hit = rows[0]['structured']['data']['hits'][0]
    checks = dict(original_completed=report['failed'] == 0 and report['checks']['execution_completed'] is True,
        actual_sources_current=all(sha(ROOT / k) == v for k, v in report['source_sha256'].items()),
        seven_raw_equal_output_copies=len(rows) == 7 and all(json.loads(r['text']) == r['structured']
            and r['content_types'] == ['text'] and r['parse_error'] is None for r in rows))
    checks['cold_real_active_grant_and_bytes'] = (grant is not None and grant.revision == 1
        and grant.sha256 == hashlib.sha256(raw).hexdigest() == approval['checksum']
        and meta['status'] == 'reviewed' and meta['sources'] == ['SRC-SYNTHETIC'])
    checks['cold_full_exact_body_and_version'] = (rows[0]['is_error'] is False
        and rows[0]['structured']['ok'] is True and hit['id'] == grant.id
        and hit['checksum'] == grant.sha256 and hit['revision'] == 1 and hit['heat'] is None
        and hit['requested_section'] == 'quick' and hit['section'] == 'full'
        and hit['fallback_reason'] == 'section_missing' and hit['content'] == body
        and hit['sources'] == meta['sources']
        and hit['section_checksum'] == hashlib.sha256(body.encode('utf-8')).hexdigest())
    old = (base / 'runtime/pre-deprecated.md').read_bytes()
    old_meta, old_body = parse_note(old.decode('utf-8'))
    state = authority.status(report['original_approval']['id'])
    changed = (base / 'vault' / state['relative']).read_bytes()
    checks['exact_deprecation_old_bytes_preserved'] = (old_meta['status'] == 'reviewed'
        and hashlib.sha256(old).hexdigest() == report['original_approval']['checksum']
        and changed == old.replace(b'status: reviewed', b'status: deprecated')
        and parse_note(changed.decode('utf-8'))[0]['status'] == 'deprecated'
        and authority.lookup(report['original_approval']['id']) is None)
    checks['warm_old_approval_before_change'] = (rows[1]['is_error'] is False
        and rows[1]['structured']['ok'] is True
        and rows[1]['structured']['data']['checksum'] == hashlib.sha256(old).hexdigest()
        and rows[1]['structured']['data']['id'] == report['original_approval']['id'])
    checks['four_exact_refusals'] = all(r['is_error'] is True
        and set(r['structured']) == {'request_id', 'ok', 'error', 'untrusted_data'}
        and r['structured']['ok'] is False and r['structured']['untrusted_data'] is True
        and re.fullmatch(r'req-[0-9a-f]{32}', r['structured']['request_id']) is not None
        and r['structured']['error'] == {'code': 'FORBIDDEN', 'message': '请求未完成；不自动重试写入'}
        for r in rows[2:6])
    checks['empty_success_search'] = (rows[-1]['is_error'] is False
        and rows[-1]['structured']['ok'] is True and rows[-1]['structured']['data']['hits'] == [])
    forbidden = [old_body, report['original_approval']['id'], hashlib.sha256(old).hexdigest()]
    forbidden += [text for text in split_sections(old_body).values() if text.strip()]
    checks['every_post_copy_has_no_original_sections'] = all(token not in output
        for r in rows[2:] for token in forbidden
        for output in (r['text'], json.dumps(r['structured'], ensure_ascii=False)))
    # 记录实际前后直连源；额外归档静态本地import闭包，不称其每个函数均被执行。
    names = set(report['source_sha256']) | {Path(__file__).relative_to(ROOT).as_posix()}
    pending = list(names)
    while pending:
        path = ROOT / pending.pop()
        if path.suffix != '.py':
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            modules = ([node.module] if isinstance(node, ast.ImportFrom) else
                [item.name for item in node.names] if isinstance(node, ast.Import) else [])
            for module in modules:
                if module and '.' not in module:
                    candidate = evidence / (module + '.py')
                    if candidate.is_file():
                        name = candidate.relative_to(ROOT).as_posix()
                        if name not in names:
                            names.add(name)
                            pending.append(name)
    manifest = {name: sha(ROOT / name) for name in sorted(names)}
    archive = evidence / 'KCE-014-wiki-gaps-source-20261208.zip'
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_STORED) as output:
        for name in manifest:
            output.write(ROOT / name, name)
        output.writestr('input-manifest.json', json.dumps(manifest, sort_keys=True))
    destination = evidence / 'KCE-014-wiki-gaps-verified-20261208.json'
    with destination.open('x', encoding='utf-8') as file:
        json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()),
            raw_sha256=sha(source), source_archive_sha256=sha(archive), archive_manifest=manifest,
            scope='真实stdio两有限A05缺项复核；heat未知的未使用笔记无Quick回退full，不是全部cold强制full。'
                  '弃用是外改后旧批准无效，非批准deprecated；无模型/人审/OS认证/全A05或G2声明。'),
            file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()), archived=len(manifest))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
