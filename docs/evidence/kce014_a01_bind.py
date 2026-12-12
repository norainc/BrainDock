"""只读关联已有真实双合成域执行与当前确定性负测；不重跑现场。"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    evidence = ROOT / 'docs/evidence'
    os_report = evidence / 'KCE-014-domains-os-snapshot-20261205-20261202.json'
    ci_report = evidence / 'KCE-014-tests-snapshot-20261205.json'
    os_result = json.loads(os_report.read_text(encoding='utf-8'))
    ci = json.loads(ci_report.read_text(encoding='utf-8'))
    checks = dict(os_original_completed=os_result['failed'] == 0 and os_result['input_unchanged'] is True,
        ci_original_completed=ci['exit_code'] == 0 and ci['test_count'] == 282 and ci['input_unchanged'] is True,
        all_os_inputs_current=all(digest(ROOT / k) == v for k, v in os_result['source_sha256'].items()),
        all_ci_inputs_current=all(digest(ROOT / k) == v for k, v in ci['input_files'].items()))
    expected_schema = {p.relative_to(ROOT).as_posix(): digest(p) for p in (ROOT / 'specs').glob('*.schema.json')}
    checks['same_five_schema_inputs'] = len(expected_schema) == 5 and all(
        os_result['source_sha256'].get(k) == v for k, v in expected_schema.items())
    volumes = os_result['volumes']
    checks['two_disjoint_four_volume_sets'] = (set(volumes) == {'a', 'b'}
        and all(set(v) == {'domain', 'inbox', 'runtime', 'private'} for v in volumes.values())
        and len({name for group in volumes.values() for name in group.values()}) == 8)
    for suffix in ('a', 'b'):
        stages = [r for r in os_result['stages'] if r['suffix'] == suffix]
        bootstrap = next(r for r in stages if r['stage'] == 'bootstrap')
        index = next(r for r in stages if r['stage'] == 'index')
        model = next(r for r in stages if r['stage'] == 'model')
        schema_mount = 'type=bind,src=' + str(ROOT / 'specs') + ',dst=/app/specs,readonly'
        checks[suffix + '_same_actual_schema_mount'] = schema_mount in bootstrap['command'] and schema_mount in index['command']
        checks[suffix + '_actual_bootstrap_and_index'] = (bootstrap['exit_code'] == 0
            and bootstrap['result']['domain'] == 'kce014-os-' + suffix
            and all(bootstrap['result']['checks'].values()) and index['exit_code'] == 0
            and all(index['result']['checks'].values()))
        checks[suffix + '_private_credential_real_eacces'] = (model['exit_code'] == 0
            and model['result']['checks']['credential-eacces'] is True
            and model['result']['checks']['no-vault-policy-index-or-other-domain'] is True)
        probes = [r for r in os_result['probes'] if r['domain'] == suffix]
        checks[suffix + '_actual_six_tool_gateway_no_cross_mount'] = (bool(probes)
            and all(r['failed'] == 0 and all(r['checks'].values()) for r in probes)
            and all(not any(other in item for other in volumes['b' if suffix == 'a' else 'a'].values())
                for r in probes for item in r['command']))
    for name in ('test_invalid_metadata', 'test_duplicate_ids_and_no_rewrite',
                 'test_duplicate_yaml_key_rejected', 'test_path_traversal_and_windows_forms',
                 'test_link_escape', 'test_windows_ambiguous_components'):
        line = name + ' (test_foundation.FoundationTests.' + name + ') ... ok'
        checks[name + '_actual_ci_ok'] = line in ci['stderr'].splitlines()
    destination = evidence / 'KCE-014-a01-bound-20261207.json'
    with destination.open('x', encoding='utf-8') as file:
        json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()),
            os_report_sha256=digest(os_report), ci_report_sha256=digest(ci_report),
            same_schema=expected_schema, independent_volumes=volumes,
            command='kce014_a01_bind.py (readonly existing evidence/source association)',
            scope='A01既定两个同机合成Linux沙箱及列举schema/路径负例；不扩为Windows多账号、模型、全A10或G1/G2。'),
            file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
