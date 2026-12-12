"""主agent当前功能验收证据关联；只读，不重跑CI或服务。"""
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EV = ROOT / 'docs/evidence'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(name):
    return json.loads((EV / name).read_text(encoding='utf-8'))


def case_ok(stderr, name):
    lines = stderr.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith(name + ' ('):
            continue
        end = next((j for j in range(index + 1, len(lines))
            if re.match(r'^test_\w+ \(', lines[j]) and not lines[j].startswith(name + ' (')), len(lines))
        block = lines[index:end]
        if line.endswith(' ... ok') or any(item.strip() == 'ok' for item in block[1:]):
            return True
    return False


def main():
    ci = load('KCE-014-tests-snapshot-20261205.json')
    checks = dict(ci_actual_success=ci['exit_code'] == 0 and ci['test_count'] == 282,
        ci_all_77_inputs_current=len(ci['input_files']) == 77
            and all(sha((ROOT / k).read_bytes()) == v for k, v in ci['input_files'].items()))
    archive = EV / 'KCE-014-full-snapshot-input-20261205.zip'
    checks['original_archive_sha_exact'] = sha(archive.read_bytes()) == '18365dd34047807e99c3b88b3d8560d674ef16b75049e28f7123d302a2350996'
    with zipfile.ZipFile(archive) as source:
        manifest = json.loads(source.read('input-manifest.json'))
        checks['all_72_original_sources_and_archive_bytes_current'] = (len(manifest) == 72
            and set(source.namelist()) == set(manifest) | {'input-manifest.json'}
            and all(sha(source.read(k)) == sha((ROOT / k).read_bytes()) == v for k, v in manifest.items()))
    required = {
        'test_principal_from_os_not_environment_username', 'test_unapproved_and_wrong_os_reviewer_refused',
        'test_publish_sources_lineage_and_grant', 'test_candidate_and_original_draft_checksum_cas',
        'test_update_cas_and_old_file_preserved', 'test_two_prepared_updates_only_one_can_publish',
        'test_resolved_source_revocation_invalidates_dependent_immediately',
        'test_declared_dependency_revision_must_match_resolved_version',
    }
    checks['a04_actual_ci_required_cases_ok'] = all(case_ok(ci['stderr'], name) for name in required)
    os_report = load('KCE-014-domains-os-snapshot-20261205-20261202.json')
    checks['actual_distinct_os_role_checks'] = os_report['failed'] == 0 and all(
        next(r for r in os_report['stages'] if r['suffix'] == suffix and r['stage'] == stage)['result']['checks'][key] is True
        for suffix in ('a', 'b') for stage, key in (
            ('bootstrap', 'reviewer_uid'), ('index', 'formal-write-denied'), ('model', 'cannot-switch-reviewer'),
            ('model', 'real-model-uid'), ('model', 'no-vault-policy-index-or-other-domain')))
    invalidation = load('KCE-014-invalidation-snapshot-20261205.json')
    data = []
    for row in invalidation['records'][:4]:
        result = row['result']
        value = result['structured_content']
        assert json.loads(''.join(b['text'] for b in result['content'] if b['type'] == 'text')) == value
        assert result['is_error'] is False and value['ok'] is True
        data.append(value['data'])
    checks['four_actual_sections_one_reference_version'] = ({r['section'] for r in data} == {'quick', 'detail', 'evidence', 'full'}
        and len({(r['id'], r['revision'], r['checksum'], tuple(r['sources'])) for r in data}) == 1
        and all(r['section_checksum'] == sha(r['content'].encode('utf-8')) for r in data))
    refs = ['KCE-014-tests-snapshot-20261205.json', 'KCE-014-domains-os-snapshot-20261205-20261202.json',
        'KCE-014-invalidation-snapshot-20261205.json', 'KCE-014-drift-live-snapshot-20261205.json',
        'KCE-014-observatory-live-snapshot-20261205.json', 'KCE-014-wiki-gaps-live-20261207T115921.json',
        'KCE-014-unknown-feedback-20261208.json', 'KCE-014-concurrent-version-live-20261207T115143.json']
    for name in refs[1:]:
        report = load(name)
        checks[name + '_original_success'] = report['failed'] == 0
        sources = report.get('source_files_sha256_before') or report.get('source_files_sha256') or report.get('source_sha256')
        assert isinstance(sources, dict)
        checks[name + '_sources_current'] = all(sha((ROOT / k).read_bytes()) == v for k, v in sources.items())
    destination = EV / 'KCE-014-functional-bound-second-20261208.json'
    with destination.open('x', encoding='utf-8') as file:
        json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()),
            reports_sha256={name: sha((EV / name).read_bytes()) for name in refs},
            prior_parser_failure='KCE-014-functional-bound-20261208.json retained: async WARNING lines split test header and standalone ok; no product rerun',
            acceptance=dict(A04='Pass within synthetic role/API contract', A05='Pass within documented Wiki/Router contract',
                A07='Pass within synthetic event semantics', A09='Pass recommendation_only functionality'),
            scope='既定合成条件逐条关联；非真人审批/反馈、生产部署、全部cold行为、实际Skill执行、'
                  '全局最优、真实Token或G1/G2。原历史失败保留。'), file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
