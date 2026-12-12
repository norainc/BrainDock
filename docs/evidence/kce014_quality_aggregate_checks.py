"""198条合成聚合器负测；只在runtime临时夹具内写文件，不调用模型。"""
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from kce014_quality_aggregate import (
    ROOT, _expected_command, _normalize_runner_sources, aggregate, sha256, _load_recoveries,
)
from kce014_quality_model_job import HARNESS_VERSION, strict_json

SOURCE_NAMES = (
    'docs/evidence/kce014_quality_model_job.py',
    'docs/evidence/kce014_quality_independent.py',
)


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def synthetic_answer(job, task, context):
    ids, quotes = [], []
    for identifier in task['expected']:
        row = next(evidence for evidence in context['evidence'] if evidence['id'] == identifier)
        content = row['content']
        if task['label'] == 'conflicting-claims':
            wanted = 'affirmative' if 'affirmative' in content.casefold() else 'negative'
            quote = next(line.strip() for line in content.splitlines()
                         if task['query'].casefold() in line.casefold() and wanted in line.casefold())
        else:
            quote = next(line.strip() for line in content.splitlines()
                         if task['query'].casefold() in line.casefold())
        ids.append(identifier)
        quotes.append(quote)
    return {
        'label': job['answer_label'], 'ids': ids, 'quotes': quotes,
        'abstain': not task['expected'], 'conflict': task['label'] == 'conflicting-claims',
    }


def build_record(base, prepared, jobs, index, native_dir, *, corrupt=None):
    job = jobs[index]
    scoring = json.loads((base / 'scoring.json').read_text(encoding='utf-8'))
    task = next(row for row in scoring['tasks'] if row['label'] == job['task_label'])
    context = next(row for row in scoring['contexts'][job['system']] if row['label'] == job['task_label'])
    answer = synthetic_answer(job, task, context)
    usage = {'input_tokens': 100, 'cached_input_tokens': 40, 'output_tokens': 12}
    events = [
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps(answer, ensure_ascii=False)}},
        {'type': 'turn.completed', 'usage': usage},
    ]
    parsed = {
        'events': events, 'unexpected_tools': [], 'errors': [], 'usage': [usage],
        'native_complete': True, 'answer': answer, 'answer_error': None,
    }
    command = _expected_command(native_dir / 'codex.exe', base)
    source_map = {
        r'docs\evidence\kce014_quality_model_job.py': sha256(ROOT / SOURCE_NAMES[0]),
        SOURCE_NAMES[1]: sha256(ROOT / SOURCE_NAMES[1]),
    }
    record = {
        'job_index': index, 'job': job, 'prepared_sha256': sha256(base / 'prepared-manifest.json'),
        'declared_model': 'gpt-6.1-sol', 'harness_version': HARNESS_VERSION,
        'command': command,
        'exit_code': 0, 'runtime_sha256': prepared['harness_runtime_sha256'],
        'elapsed_seconds': 1.25, 'parsed': parsed, 'mapped_answer': None,
        'quality': {'passed': True},  # Aggregator must ignore this cached/forged score.
        'input_sha256': {name: sha256(base / name) for name in
                         ('protocol.json', 'jobs.json', 'scoring.json', 'answer-schema.json')},
        'input_unchanged': True,
        'runner_source_sha256': source_map,
    }
    if corrupt == 'wrong-version':
        record['harness_version'] = 'codex-cli 0.173.0'
    elif corrupt == 'wrong-prepared':
        record['prepared_sha256'] = '0' * 64
    elif corrupt == 'wrong-runtime':
        record['runtime_sha256'] = dict(record['runtime_sha256'], **{'codex-code-mode-host.exe': '0' * 64})
    elif corrupt == 'wrong-prompt':
        record['job'] = dict(job, prompt_sha256='0' * 64)
    elif corrupt == 'native-failed':
        events.append({'type': 'turn.failed', 'error': {'message': 'synthetic failure'}})
    elif corrupt == 'no-usage':
        events[-1].pop('usage')
        parsed['usage'] = []
    elif corrupt == 'wrong-answer':
        answer['ids'] = []
        answer['quotes'] = []
        answer['abstain'] = True
        events[0]['item']['text'] = json.dumps(answer)
        parsed['answer'] = answer
    elif corrupt == 'no-sandbox':
        command.remove('--sandbox')
    elif corrupt == 'changed-reasoning':
        command[command.index('model_reasoning_effort="medium"')] = 'model_reasoning_effort="high"'
    elif corrupt == 'missing-disabled-feature':
        del command[command.index('--disable'):command.index('--disable') + 2]
    elif corrupt == 'duplicate-model-flag':
        command[command.index('--model'):command.index('--model')] = ['--model', 'gpt-6.1-sol', '--model', 'other']
    elif corrupt == 'source-normalized-duplicate':
        record['runner_source_sha256'][SOURCE_NAMES[0]] = record['runner_source_sha256'][
            r'docs\evidence\kce014_quality_model_job.py']
    elif corrupt == 'source-traversal':
        record['runner_source_sha256'] = {'..\\outside.py': '0' * 64}
    return record


def write_results(base, prepared, jobs, native_dir):
    directory = base / 'results'
    directory.mkdir(exist_ok=True)
    for index in range(198):
        dump(directory / f'job-{index:03d}.json', build_record(base, prepared, jobs, index, native_dir))


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def old_weak_header_accepts(command):
    """Reproduce the earlier incomplete head/first-model predicate for explicit red proof."""
    return (len(command) >= 3 and Path(command[0]).name.lower() == 'codex.exe'
            and command[1:3] == ['--no-daemon', 'exec'] and '--model' in command
            and command[command.index('--model') + 1:command.index('--model') + 2] == ['gpt-6.1-sol'])


def main():
    source = ROOT / 'runtime/kce014/quality-independent-20261206T040928Z'
    with tempfile.TemporaryDirectory(dir=ROOT / 'runtime/kce014', prefix='quality-independent-aggregate-') as temp:
        base = Path(temp)
        shutil.copytree(source, base, dirs_exist_ok=True, ignore=shutil.ignore_patterns('results'))
        prepared = strict_json((base / 'prepared-manifest.json').read_text(encoding='utf-8'))
        native_temp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime/kce014', prefix='quality-native-aggregate-')
        native_dir = Path(native_temp.name)
        exe_bytes, host_bytes = b'SYNTHETIC_CODEX_EXE', b'SYNTHETIC_CODE_MODE_HOST'
        (native_dir / 'codex.exe').write_bytes(exe_bytes)
        (native_dir / 'codex-code-mode-host.exe').write_bytes(host_bytes)
        prepared['harness_executable_sha256'] = hashlib.sha256(exe_bytes).hexdigest()
        prepared['harness_runtime_sha256'] = {
            'codex.exe': hashlib.sha256(exe_bytes).hexdigest(),
            'codex-code-mode-host.exe': hashlib.sha256(host_bytes).hexdigest(),
        }
        dump(base / 'prepared-manifest.json', prepared)
        prepared_sha = sha256(base / 'prepared-manifest.json')
        jobs = strict_json((base / 'jobs.json').read_text(encoding='utf-8'))['jobs']
        write_results(base, prepared, jobs, native_dir)

        # Explicit quota-only replacement, with untouched original failure and exact command/cwd.
        original_path = base / 'results/job-000.json'
        valid = strict_json(original_path.read_text(encoding='utf-8'))
        original = dict(valid, exit_code=1, completed_at='2026-12-06T04:57:30+00:00')
        message = 'Synthetic usage limit; try again at 4:55 PM.'
        original['parsed'] = dict(answer=None, usage=[], native_complete=False, unexpected_tools=[],
            errors=[dict(type='error', message=message), dict(type='turn.failed', error=dict(message=message))], events=[dict(type='thread.started'),
                dict(type='turn.started'), dict(type='error', message=message),
                dict(type='turn.failed', error=dict(message=message))])
        dump(original_path, original)
        recovery_dir = ROOT / 'runtime/kce014' / f'quality-recovery-{base.name}-000'
        recovery_dir.mkdir(exist_ok=False)
        try:
            receipt_path = native_dir / 'quota.json'
            dump(receipt_path, dict(source_sha256=sha256(original_path),
                original_observed_at=original['completed_at'], platform_message=message,
                reset_at_interpreted='2026-12-06T16:55:00+08:00'))
            driver_sources = {name: sha256(ROOT / name) for name in (
                'docs/evidence/kce014_quality_recover.py', 'docs/evidence/kce014_quality_aggregate.py')}
            replacement = dict(valid, completed_at='2026-12-06T10:00:00+00:00',
                native_lifecycle=dict(root_exit_confirmed=True, errors=[]), postverification_errors=[],
                recovery_driver_source_sha256=driver_sources,
                recovery=dict(original_failure_sha256=sha256(original_path), original_failure=str(original_path),
                    quota_receipt_sha256=sha256(receipt_path), quota_receipt=str(receipt_path),
                    unchanged_command_prompt_cwd=True, operational_order_deviation=True))
            replacement_path = recovery_dir / 'result.json'
            dump(replacement_path, replacement)
            row = dict(job_index=0, original_failure_sha256=sha256(original_path),
                replacement=str(replacement_path), replacement_sha256=sha256(replacement_path),
                quota_receipt=str(receipt_path), quota_receipt_sha256=sha256(receipt_path),
                recovery_driver_source_sha256=driver_sources)
            manifest = dict(version=1, prepared_sha256=prepared_sha, source_fixture=str(base), recoveries=[row])
            map_path = native_dir / 'recovery-map.json'
            dump(map_path, manifest)
            recovered = aggregate(base, prepared_sha, recovery_map_path=map_path, recovery_map_sha=sha256(map_path))
            check(recovered['complete'] and recovered['native_attempts_including_quota_interruptions'] == 199,
                  'explicit quota recovery must preserve failure and count extra attempt')
            check(len(recovered['operational_interruptions']) == 1, 'quota interruption must stay visible')
            check(not aggregate(base, prepared_sha)['complete'], 'unmapped original quota must never count as success')
            for bad in ('map-sha', 'duplicate', 'answer-in-original', 'source-sha'):
                changed = json.loads(json.dumps(manifest))
                if bad == 'duplicate': changed['recoveries'].append(dict(row))
                if bad == 'source-sha': changed['recoveries'][0]['recovery_driver_source_sha256'] = {}
                if bad == 'answer-in-original':
                    altered = dict(original, parsed=dict(original['parsed'], answer={'abstain': True}))
                    dump(original_path, altered)
                    changed['recoveries'][0]['original_failure_sha256'] = sha256(original_path)
                dump(map_path, changed)
                try:
                    _load_recoveries(base, prepared_sha, map_path,
                                     '0' * 64 if bad == 'map-sha' else sha256(map_path))
                except ValueError:
                    pass
                else:
                    raise AssertionError('unsafe recovery map accepted: ' + bad)
                dump(original_path, original)
        finally:
            # Only this newly created, explicitly checked temporary sibling is removed.
            assert recovery_dir.resolve().parent == (ROOT / 'runtime/kce014').resolve()
            assert recovery_dir.name == f'quality-recovery-{base.name}-000'
            shutil.rmtree(recovery_dir)
            dump(original_path, valid)

        # The previously weak command predicate incorrectly accepted these bypass vectors.
        for corruption in ('no-sandbox', 'changed-reasoning', 'missing-disabled-feature', 'duplicate-model-flag'):
            weak = build_record(base, prepared, jobs, 0, native_dir, corrupt=corruption)['command']
            check(old_weak_header_accepts(weak), f'legacy head-only predicate should expose {corruption}')
            check(weak != _expected_command(native_dir / 'codex.exe', base),
                  f'{corruption} vector must differ from the frozen full command')
        raw_sources = {
            r'docs\evidence\kce014_quality_model_job.py': sha256(ROOT / SOURCE_NAMES[0]),
            SOURCE_NAMES[1]: sha256(ROOT / SOURCE_NAMES[1]),
        }
        canonical_sources = {name: sha256(ROOT / name) for name in SOURCE_NAMES}
        check(raw_sources != canonical_sources and _normalize_runner_sources(raw_sources) == canonical_sources,
              'real Windows backslash source key must normalize and remain accepted')
        for bad_sources in (
                {r'docs\evidence\kce014_quality_model_job.py': raw_sources[r'docs\evidence\kce014_quality_model_job.py'],
                 SOURCE_NAMES[0]: raw_sources[r'docs\evidence\kce014_quality_model_job.py']},
                {'..\\outside.py': '0' * 64},
                {'C:\\outside.py': '0' * 64},
                {'\\absolute.py': '0' * 64}):
            try:
                _normalize_runner_sources(bad_sources)
            except ValueError:
                pass
            else:
                raise AssertionError('duplicate-normalized, drive, absolute, or traversal source path must reject')
        print('legacy command/source red cases reproduced; Windows source-key positive accepted', flush=True)

        full = aggregate(base, prepared_sha)
        check(full['complete'], 'all 198 synthetic native records should aggregate')
        check(full['fixed_jobs'] == 198 and len(full['cells']) == 6, 'fixed 198 denominator and 6 cells')
        check(all(row['denominator'] == 33 and row['correct'] == 33 for row in full['cells']),
              'all synthetic exact source answers should score 33 per cell')
        check(full['narrow_deterministic_grounding_relative_quality']['status'] == 'Pass',
              'zero relative quality loss passes only the narrow deterministic gate')
        check(all(row['sums'] == {'input_tokens': 9900, 'cached_input_tokens': 3960, 'output_tokens': 1188}
                  for row in full['usage'].values()), 'CLI usage sums retain raw dimensions')
        check(all(row['elapsed_seconds_model_invocation_only_median'] == 1.25
                  for row in full['usage'].values()), 'elapsed is invocation-only')
        check(full['composer_calls'] is None and full['human_review'].startswith('Not tested'),
              'Composer and human review are never inferred')

        result_dir = base / 'results'
        original = (result_dir / 'job-000.json').read_bytes()
        for corruption in ('wrong-version', 'wrong-prepared', 'wrong-runtime', 'wrong-prompt',
                           'native-failed', 'no-usage', 'no-sandbox', 'changed-reasoning',
                           'missing-disabled-feature', 'duplicate-model-flag',
                           'source-normalized-duplicate', 'source-traversal'):
            dump(result_dir / 'job-000.json', build_record(base, prepared, jobs, 0, native_dir, corrupt=corruption))
            failed = aggregate(base, prepared_sha)
            check(not failed['complete'], f'{corruption} must block completeness')
            cell = next(row for row in failed['cells'] if row['round'] == 1 and row['system'] == 'bm_full_read')
            check(cell['correct'] == 0 and not cell['structurally_valid'],
                  f'{corruption} must invalidate the entire fixed-33 cell')
            (result_dir / 'job-000.json').write_bytes(original)

        # Two incorrect but structurally valid KCE answers exceed 5pp; forged cached quality=true is ignored.
        originals = {}
        for index in (33, 34):
            path = result_dir / f'job-{index:03d}.json'
            originals[index] = path.read_bytes()
            dump(path, build_record(base, prepared, jobs, index, native_dir, corrupt='wrong-answer'))
        quality_fail = aggregate(base, prepared_sha)
        kce_cell = next(row for row in quality_fail['cells'] if row['round'] == 1 and row['system'] == 'kce_quick')
        check(quality_fail['complete'] and kce_cell['correct'] == 31
              and quality_fail['narrow_deterministic_grounding_relative_quality']['status'] == 'Fail',
              'recomputed 31/33 versus 33/33 must fail 5pp despite forged quality booleans')
        for index, raw in originals.items():
            (result_dir / f'job-{index:03d}.json').write_bytes(raw)

        missing_path = result_dir / 'job-197.json'
        missing = missing_path.read_bytes()
        missing_path.unlink()
        partial = aggregate(base, prepared_sha, require_complete=False)
        check(not partial['complete'] and len(partial['missing_results']) == 1,
              'missing canonical result is explicit with fixed 198 denominator')
        last_cell = next(row for row in partial['cells'] if row['round'] == 3 and row['system'] == 'kce_quick')
        check(last_cell['denominator'] == 33 and last_cell['correct'] == 0,
              'missing task invalidates its full 33-question cell')
        dump(missing_path, strict_json(missing.decode('utf-8')))

        (result_dir / 'job-198.json').write_bytes(original)
        extra = aggregate(base, prepared_sha)
        check(not extra['complete'] and extra['global_errors'], 'extra result index must not be pooled')
        (result_dir / 'job-198.json').unlink()

        duplicate = strict_json((result_dir / 'job-001.json').read_text(encoding='utf-8'))
        duplicate['job_index'] = 0
        dump(result_dir / 'job-001.json', duplicate)
        dup_report = aggregate(base, prepared_sha)
        affected = next(row for row in dup_report['cells'] if row['round'] == 1 and row['system'] == 'bm_full_read')
        check(not dup_report['complete'] and affected['correct'] == 0,
              'duplicate job index fails closed instead of increasing a numerator')

        try:
            aggregate(base, '0' * 64)
        except (ValueError, AssertionError):
            pass
        else:
            raise AssertionError('wrong external prepared manifest SHA must reject')

        (native_dir / 'codex.exe').write_bytes(b'ALTERED_SYNTHETIC_EXE')
        mutated_runtime = aggregate(base, prepared_sha)
        check(not mutated_runtime['complete'], 'changed on-disk executable bytes must fail without executing it')
        native_temp.cleanup()
    print('quality aggregate synthetic checks passed; 198 jobs; no model calls')


if __name__ == '__main__':
    main()
