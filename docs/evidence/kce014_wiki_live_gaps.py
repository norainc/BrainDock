"""A05真实stdio补未使用且无Quick笔记回退、外部弃用失效；不调用模型。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
sys.path.insert(0, str(ROOT / 'docs/evidence'))
import yaml
from mcp import Client, StdioServerParameters
from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.knowledge import parse_note
from kce_core.publication.authority import PublicationAuthority
from kce_core.wiki import split_sections
from kce014_full_authority_import import checked
from kce014_concurrent_delete import collect_response, safe_error_response, no_old_values


def sha(path):
    return hashlib.sha256(checked(path).read_bytes()).hexdigest()


async def main():
    evidence = ROOT / 'docs/evidence'
    source = evidence / 'KCE-014-live-wiki-gaps-20261207.json'
    live = json.loads(source.read_text(encoding='utf-8'))
    assert live['failed'] == 0
    base = checked(Path(live['fixture']))
    assert base.parent == ROOT / 'runtime/kce012'
    claim = base / 'runtime/wiki-gaps-started.json'
    with claim.open('x', encoding='utf-8') as file:
        json.dump(dict(pid=os.getpid()), file)
    destination = evidence / ('KCE-014-wiki-gaps-' + base.name + '.json')
    assert not destination.exists()
    authority = PublicationAuthority(base / 'vault', 'synthetic-harness')
    original = authority.lookup(live['model_asset']['id'])
    assert original and original.revision == live['model_asset']['revision'] == 1
    assert original.sha256 == live['model_asset']['checksum']
    assert original.access_epoch == live['model_asset']['access_epoch']
    backend = BasicMemoryCLI(base / 'vault', base / 'runtime/bm')
    metadata, _ = parse_note(checked(base / 'vault/inbox/model.md').read_text(encoding='utf-8'))
    metadata.update(id='KB-KCE014-COLD-GAP', title='Synthetic unused coldgapmarker', status='draft')
    cold_draft = base / 'vault/inbox/cold-gap.md'
    cold_body = 'coldgapmarker KCE014_COLD_FULL_PROOF\nOnly synthetic unused evidence; source SRC-SYNTHETIC.'
    with cold_draft.open('x', encoding='utf-8') as file:
        file.write('---\n' + yaml.safe_dump(metadata) + '---\n\n' + cold_body)
    candidate = await asyncio.to_thread(authority.prepare, 'inbox/cold-gap.md', 'wiki/cold-gap.md', normalizer=backend.normalize)
    approved = await authority.approve(candidate['candidate_id'], candidate['sha256'], indexer=backend.index, backend=backend)
    approved_cold_raw = checked(base / 'vault/wiki/cold-gap.md').read_bytes()
    assert hashlib.sha256(approved_cold_raw).hexdigest() == approved['checksum']
    _, approved_cold_body = parse_note(approved_cold_raw.decode('utf-8'))
    files = list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
    files += [Path(__file__), ROOT / 'scripts/kce-mcp.py', source,
        evidence / 'kce014_concurrent_delete.py', evidence / 'kce014_full_authority_import.py']
    hashes = {p.relative_to(ROOT).as_posix(): sha(p) for p in files}
    private = base / 'runtime/wiki-gaps-private'
    private.mkdir(exist_ok=False)
    env = {key: '' for key in DEFAULT_INHERITED_ENV_VARS}
    env.update({key: value for key, value in os.environ.items() if key.upper() in
        {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}})
    env.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', HOME=str(private), USERPROFILE=str(private),
        APPDATA=str(private / 'appdata'), LOCALAPPDATA=str(private / 'localappdata'))
    params = StdioServerParameters(command=sys.executable,
        args=['-I', str(ROOT / 'scripts/kce-mcp.py'), '--config', str(base / 'deployment.yaml')], env=env)
    checks, rows, completed, alteration = {}, [], False, None
    try:
        async with Client(params, mode='legacy', read_timeout_seconds=120, cache=None) as client:
            async def call(name, arguments):
                return collect_response(await client.call_tool(name, arguments), rows)
            value = await call('kb_search', dict(query='coldgapmarker'))
            hits = value.get('data', {}).get('hits', [])
            checks['unused_note_discovered_without_heat'] = (value['ok'] is True and len(hits) == 1
                and hits[0]['id'] == approved['id'] and hits[0]['heat'] is None)
            checks['missing_quick_falls_back_same_approved_full'] = (len(hits) == 1
                and hits[0]['section'] == 'full' and hits[0]['requested_section'] == 'quick'
                and hits[0]['fallback_reason'] == 'section_missing' and hits[0]['content'] == approved_cold_body
                and 'KCE014_COLD_FULL_PROOF' in hits[0]['content']
                and hits[0]['revision'] == 1 and hits[0]['checksum'] == approved['checksum']
                and hits[0]['sources'] == ['SRC-SYNTHETIC'])
            warm = await call('kb_read', dict(id=original.id, revision=1, section='quick'))
            checks['original_approved_before_deprecation'] = warm['ok'] is True and 'KCE012_READ_PROOF' in warm['data']['content']
            note = checked(base / 'vault' / original.relative)
            raw = note.read_bytes()
            assert hashlib.sha256(raw).hexdigest() == original.sha256 and raw.count(b'status: reviewed') == 1
            _, old_body = parse_note(raw.decode('utf-8'))
            old_sections = split_sections(old_body)
            forbidden = ('KCE012_READ_PROOF', warm['data']['content'], original.id, original.sha256,
                old_body, *[value for value in old_sections.values() if value.strip()])
            # 新合成现场的外部改动；保留原字节，不重写批准，不重建索引或恢复旧许可。
            with (base / 'runtime/pre-deprecated.md').open('xb') as file:
                file.write(raw)
            changed = raw.replace(b'status: reviewed', b'status: deprecated')
            note.write_bytes(changed)
            alteration = dict(before_sha256=hashlib.sha256(raw).hexdigest(), after_sha256=sha(note),
                retained_relative='runtime/pre-deprecated.md', reindexed_after_change=False)
            checks['actual_deprecated_bytes_and_old_grant_invalid'] = authority.lookup(original.id) is None \
                and parse_note(changed.decode('utf-8'))[0]['status'] == 'deprecated'
            start = len(rows)
            for section in ('quick', 'detail', 'evidence', 'full'):
                await call('kb_read', dict(id=original.id, revision=1, section=section))
                checks['deprecated_' + section + '_refused'] = safe_error_response(rows[-1], ('FORBIDDEN',))
            value = await call('kb_search', dict(query='harnessprobe'))
            checks['deprecated_search_empty'] = value['ok'] is True and value['data']['hits'] == [] and rows[-1]['is_error'] is False
            checks['all_deprecated_outputs_without_old_data'] = all(no_old_values(row, forbidden) for row in rows[start:])
            checks['both_output_copies_agree'] = all(row['text_structured_agree'] for row in rows)
            checks['all_source_files_unchanged'] = all(sha(ROOT / name) == value for name, value in hashes.items())
            completed = True
    finally:
        checks['execution_completed'] = completed
        report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), checks=checks,
            failed=sum(v is not True for v in checks.values()), responses=rows, cold_approval=approved,
            original_approval=live['model_asset'], alteration=alteration, source_sha256=hashes,
            scope='未使用/未知heat的合成知识，无Quick才回退同份已审全文；不是所有cold强制全文。'
                  '外部deprecated字节使旧批准失效；没有批准deprecated或自动reindex。无模型/人审/性能或全A05/G2声明。')
        with destination.open('x', encoding='utf-8') as file:
            json.dump(report, file, ensure_ascii=False, indent=2)
        print(json.dumps(dict(report=destination.name, checks=len(checks), failed=report['failed'])))
    assert completed and not report['failed']


if __name__ == '__main__':
    asyncio.run(main())
