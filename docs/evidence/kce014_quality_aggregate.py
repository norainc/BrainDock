"""只读聚合KCE-014冻结的198条单题原生质量回执；不调用模型。"""
import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from kce014_quality_model_job import strict_json, verify_native_runtime, verify_prepared
from kce014_full_authority_import import checked as checked_input, relative as checked_relative
from kce014_quality_independent import (
    EvaluationError,
    HARNESS_VERSION,
    map_opaque_answer_label,
    score_one,
    score_round,
    score_runs,
)

SYSTEMS = ('bm_full_read', 'kce_quick')
ROUNDS = (1, 2, 3)
TOTAL = 198
PER_CELL = 33
RESULT_RE = re.compile(r'^job-(\d{3})\.json$')
SIDECAR_RE = re.compile(r'^job-(\d{3})-(attempt|started)\.json$')


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def _inside(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except (OSError, ValueError):
        return False


def _read(path):
    return strict_json(Path(path).read_text(encoding='utf-8'))


def _strict_usage(value):
    names = ('input_tokens', 'cached_input_tokens', 'output_tokens')
    return (isinstance(value, dict)
            and all(type(value.get(name)) is int and value[name] >= 0 for name in names)
            and value['input_tokens'] > 0
            and value['cached_input_tokens'] <= value['input_tokens'])


def _event_answer(parsed, expected_label):
    events = parsed.get('events')
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        raise ValueError('native events must be an array of objects')
    for event in events:
        if not isinstance(event.get('type'), str):
            raise ValueError('native event type missing')
        if event['type'].startswith('item.') and (
                not isinstance(event.get('item'), dict)
                or not isinstance(event['item'].get('type'), str)):
            raise ValueError('native item event shape invalid')
    errors = [event for event in events if event.get('type') in {'error', 'turn.failed'}]
    turns = [event for event in events if event.get('type') == 'turn.completed']
    items = [event['item'] for event in events if event.get('type') == 'item.completed']
    observed_items = [event['item'] for event in events
                      if event.get('type', '').startswith('item.') and 'item' in event]
    unexpected = [item for item in observed_items if item.get('type') not in {'agent_message', 'reasoning'}]
    messages = [item.get('text') for item in items if item.get('type') == 'agent_message']
    if errors or unexpected or len(turns) != 1 or len(messages) != 1 or not isinstance(messages[0], str):
        raise ValueError('native event stream incomplete, failed, or contains unexpected tool activity')
    answer = strict_json(messages[0])
    if not isinstance(answer, dict) or answer.get('label') != expected_label:
        raise ValueError('opaque answer label mismatch')
    usage = turns[0].get('usage')
    if not _strict_usage(usage):
        raise ValueError('native usage absent or invalid')
    if parsed.get('native_complete') is not True:
        raise ValueError('native_complete must be true')
    if parsed.get('errors') != [] or parsed.get('unexpected_tools') != []:
        raise ValueError('parsed error/tool summary is inconsistent')
    if parsed.get('usage') != [usage]:
        raise ValueError('parsed usage does not match native turn event')
    if parsed.get('answer') != answer:
        raise ValueError('parsed answer does not match original native event')
    if parsed.get('answer_error') is not None:
        raise ValueError('parsed answer carries an error marker')
    return answer, usage


def _expected_input_hashes(base):
    names = ('protocol.json', 'jobs.json', 'scoring.json', 'answer-schema.json')
    return {name: sha256(base / name) for name in names}


def _expected_command(executable, base):
    """Mirror the frozen single-job runner command exactly; duplicate or changed flags fail."""
    return [str(executable), '--no-daemon', 'exec', '--ignore-user-config', '--ephemeral',
            '--skip-git-repo-check', '--sandbox', 'read-only', '--json', '--model', 'gpt-6.1-sol',
            '--cd', str(checked_input(base / 'consumer')), '--disable', 'apps', '--disable', 'shell_tool',
            '--disable', 'multi_agent', '--disable', 'multi_agent_v2', '--disable', 'view_image',
            '--disable', 'image_generation', '--disable', 'goals', '-c', 'model_reasoning_effort="medium"',
            '-c', 'web_search="disabled"', '-c', 'analytics.enabled=false', '-c', 'otel.exporter="none"',
            '--output-schema', str(checked_input(base / 'answer-schema.json')), '-']


def _normalize_runner_sources(value):
    if not isinstance(value, dict):
        raise ValueError('runner source SHA map missing')
    normalized = {}
    for raw_name, digest in value.items():
        if not isinstance(raw_name, str):
            raise ValueError('runner source path must be text')
        name = raw_name.replace('\\', '/')
        try:
            checked_relative(name)
        except (AssertionError, TypeError, ValueError):
            raise ValueError('unsafe runner source relative path') from None
        if name in normalized:
            raise ValueError('duplicate runner source path after separator normalization')
        normalized[name] = digest
    return normalized


def _cell_key(job):
    return job['round'], job['system']


def _new_cell(round_number, system):
    return {
        'round': round_number,
        'system': system,
        'denominator': PER_CELL,
        'correct': 0,
        'valid_records': 0,
        'structurally_valid': True,
        'errors': [],
        'questions': [],
        '_answers': [],
    }


def _median(values):
    return statistics.median(values) if values else None


def _load_recoveries(base, prepared_sha, map_path, map_sha):
    if map_path is None and map_sha is None:
        return {}, []
    if map_path is None or not isinstance(map_sha, str) or not re.fullmatch('[0-9a-f]{64}', map_sha):
        raise ValueError('recovery map path and externally trusted SHA are both required')
    path = checked_input(Path(map_path).absolute())
    if not path.is_relative_to(ROOT / 'runtime') or path.stat().st_size > 256 * 1024 or sha256(path) != map_sha:
        raise ValueError('recovery map path/budget/external SHA mismatch')
    manifest = _read(path)
    if (manifest.get('version') != 1 or manifest.get('prepared_sha256') != prepared_sha
            or manifest.get('source_fixture') != str(base)):
        raise ValueError('recovery map does not bind exact frozen fixture')
    rows = manifest.get('recoveries')
    if not isinstance(rows, list) or not 1 <= len(rows) <= TOTAL:
        raise ValueError('recovery map entries invalid')
    # Imported only on explicit recovery; module import never executes its model entry point.
    from kce014_quality_recover import quota_without_answer, verify_quota_receipt
    replacements, interruptions = {}, []
    for row in rows:
        index = row.get('job_index') if isinstance(row, dict) else None
        if type(index) is not int or not 0 <= index < TOTAL or index in replacements:
            raise ValueError('duplicate/invalid recovery job index')
        original_path = checked_input(base / 'results' / f'job-{index:03d}.json')
        original = _read(original_path)
        original_sha = sha256(original_path)
        if original_sha != row.get('original_failure_sha256') or not quota_without_answer(original):
            raise ValueError('recovery cannot replace an answer, non-quota error, or changed original failure')
        replacement = checked_input(Path(row['replacement']).absolute())
        expected_dir = ROOT / 'runtime/kce014' / f'quality-recovery-{base.name}-{index:03d}'
        if replacement != expected_dir / 'result.json' or sha256(replacement) != row.get('replacement_sha256'):
            raise ValueError('replacement must be exact separate recovery path and trusted SHA')
        record = _read(replacement)
        for key in ('job_index', 'job', 'prepared_sha256', 'input_sha256', 'runtime_sha256',
                    'harness_version', 'declared_model'):
            if original.get(key) != record.get(key):
                raise ValueError('original quota failure and replacement identity/input mismatch')
        if (original.get('job_index') != index or original.get('prepared_sha256') != prepared_sha
                or _normalize_runner_sources(original.get('runner_source_sha256'))
                != _normalize_runner_sources(record.get('runner_source_sha256'))):
            raise ValueError('original quota record frozen source/slot mismatch')
        link = record.get('recovery', {})
        if (record.get('job_index') != index or link.get('original_failure_sha256') != original_sha
                or link.get('original_failure') != str(original_path)
                or link.get('unchanged_command_prompt_cwd') is not True
                or link.get('operational_order_deviation') is not True
                or record.get('command') != original.get('command')):
            raise ValueError('replacement does not preserve exact original invocation and failure link')
        lifecycle = record.get('native_lifecycle', {})
        if lifecycle.get('root_exit_confirmed') is not True or lifecycle.get('errors') != [] or record.get('postverification_errors') != []:
            raise ValueError('recovery native lifecycle or postverification failed')
        receipt_path = checked_input(Path(row['quota_receipt']).absolute())
        receipt_sha = sha256(receipt_path)
        if (not receipt_path.is_relative_to(ROOT / 'runtime')
                or receipt_sha != row.get('quota_receipt_sha256')
                or link.get('quota_receipt_sha256') != receipt_sha
                or link.get('quota_receipt') != str(receipt_path)):
            raise ValueError('replacement quota receipt binding mismatch')
        receipt = _read(receipt_path)
        if (receipt.get('original_observed_at') != original.get('completed_at')
                or receipt.get('platform_message') != original['parsed']['events'][2]['message']):
            raise ValueError('quota receipt time/message differs from original native failure')
        reset = verify_quota_receipt(receipt, original_sha, datetime.now(timezone.utc))
        completed = datetime.fromisoformat(record['completed_at'])
        if completed.tzinfo is None or completed < reset:
            raise ValueError('replacement predates actual quota reset')
        driver_sources = {name: sha256(ROOT / name) for name in (
            'docs/evidence/kce014_quality_recover.py', 'docs/evidence/kce014_quality_aggregate.py')}
        normalized = _normalize_runner_sources(record.get('recovery_driver_source_sha256'))
        if normalized != driver_sources or row.get('recovery_driver_source_sha256') != driver_sources:
            raise ValueError('actual recovery execution source SHA mismatch')
        replacements[index] = replacement
        interruptions.append(dict(job_index=index, original_failure=str(original_path),
            original_failure_sha256=original_sha, original_completed_at=original.get('completed_at'),
            original_errors=original['parsed']['errors'], original_usage=None,
            replacement=str(replacement), replacement_sha256=sha256(replacement),
            quota_receipt_sha256=receipt_sha, reset_at=reset.isoformat(),
            operational_order_deviation=True, original_failed_attempt_retained=True))
    return replacements, interruptions


def aggregate(base, prepared_sha, *, require_complete=True, recovery_map_path=None, recovery_map_sha=None):
    """验证冻结包、逐题重算并输出固定198分母的6个system/round单元。"""
    base = Path(base).absolute()
    if base.parent != ROOT / 'runtime/kce014' or not base.name.startswith('quality-independent-'):
        raise ValueError('fixture must be a direct child of runtime/kce014')
    prepared = verify_prepared(base, prepared_sha)
    replacements, interruptions = _load_recoveries(base, prepared_sha, recovery_map_path, recovery_map_sha)
    protocol = _read(base / 'protocol.json')
    jobs_doc = _read(base / 'jobs.json')
    scoring = _read(base / 'scoring.json')
    if (protocol.get('task') != 'KCE-014'
            or protocol.get('total_independent_jobs') != TOTAL
            or protocol.get('rounds') != list(ROUNDS)
            or protocol.get('systems') != list(SYSTEMS)
            or protocol.get('tasks_per_system_per_round') != PER_CELL
            or protocol.get('model') != 'gpt-6.1-sol'
            or protocol.get('expected_harness_version') != HARNESS_VERSION
            or protocol.get('real_model_quality_or_token_pass') is not False):
        raise ValueError('frozen protocol identity or scope mismatch')
    if not isinstance(protocol.get('source_sha256'), dict) or not protocol['source_sha256']:
        raise ValueError('protocol product source SHA manifest missing')
    expected_inputs = protocol.get('inputs_sha256')
    if not isinstance(expected_inputs, dict) or scoring.get('input_sha256') != expected_inputs:
        raise ValueError('prepared scoring/benchmark input SHA mismatch')
    if _sha_bytes((base / 'protocol.json').read_bytes()) != scoring.get('protocol_sha256'):
        raise ValueError('protocol SHA does not match scoring binding')
    if _sha_bytes((base / 'answer-schema.json').read_bytes()) != scoring.get('answer_schema_sha256'):
        raise ValueError('answer schema SHA does not match scoring binding')
    tasks = scoring.get('tasks')
    contexts = scoring.get('contexts')
    if not isinstance(tasks, list) or len(tasks) != PER_CELL or not isinstance(contexts, dict) or set(contexts) != set(SYSTEMS):
        raise ValueError('frozen scoring task/context shape invalid')
    labels = [task.get('label') for task in tasks if isinstance(task, dict)]
    if len(labels) != PER_CELL or len(set(labels)) != PER_CELL:
        raise ValueError('frozen task labels must be unique and complete')
    if any(not isinstance(contexts[system], list) or len(contexts[system]) != PER_CELL for system in SYSTEMS):
        raise ValueError('each system must contain 33 frozen contexts')

    jobs = jobs_doc.get('jobs') if isinstance(jobs_doc, dict) else None
    if (jobs_doc.get('count') != TOTAL or not isinstance(jobs, list) or len(jobs) != TOTAL
            or protocol.get('total_independent_jobs') != jobs_doc.get('count')):
        raise ValueError('prepared job manifest must contain exactly 198 jobs')
    task_by_label = {task['label']: task for task in tasks}
    context_by_system = {
        system: {row.get('label'): row for row in contexts[system] if isinstance(row, dict)}
        for system in SYSTEMS
    }
    if any(len(context_by_system[system]) != PER_CELL for system in SYSTEMS):
        raise ValueError('frozen context labels must be unique')

    base_input_hashes = _expected_input_hashes(base)
    runtime_hashes = prepared.get('harness_runtime_sha256')
    if (not isinstance(runtime_hashes, dict)
            or set(runtime_hashes) != {'codex.exe', 'codex-code-mode-host.exe'}
            or runtime_hashes.get('codex.exe') != prepared.get('harness_executable_sha256')
            or prepared.get('harness_version') != HARNESS_VERSION):
        raise ValueError('frozen native runtime/version binding incomplete')
    runner_sources = {
        'docs/evidence/kce014_quality_model_job.py': sha256(ROOT / 'docs/evidence/kce014_quality_model_job.py'),
        'docs/evidence/kce014_quality_independent.py': sha256(ROOT / 'docs/evidence/kce014_quality_independent.py'),
    }
    verified_native_paths = {}
    cells = {(round_number, system): _new_cell(round_number, system)
             for round_number in ROUNDS for system in SYSTEMS}
    expected_job_names = {f'job-{index:03d}.json' for index in range(TOTAL)}
    global_errors = []
    results_dir = base / 'results'
    if results_dir.exists():
        if results_dir.is_symlink() or not results_dir.is_dir() or not _inside(results_dir, base):
            raise ValueError('unsafe result directory')
        seen_indices = set()
        for entry in results_dir.iterdir():
            if entry.is_symlink() or not _inside(entry, results_dir):
                global_errors.append(f'unsafe result entry: {entry.name}')
                continue
            match = RESULT_RE.fullmatch(entry.name)
            sidecar = SIDECAR_RE.fullmatch(entry.name)
            if match:
                idx = int(match.group(1))
                if idx >= TOTAL:
                    global_errors.append(f'extra canonical result index: {entry.name}')
                if idx in seen_indices:
                    global_errors.append(f'duplicate result index: {idx}')
                seen_indices.add(idx)
            elif sidecar:
                if int(sidecar.group(1)) >= TOTAL or not entry.is_file():
                    global_errors.append(f'invalid result sidecar: {entry.name}')
            else:
                global_errors.append(f'unexpected result artifact: {entry.name}')
    else:
        seen_indices = set()
    present_names = {f'job-{idx:03d}.json' for idx in seen_indices}
    missing = sorted(expected_job_names - present_names)
    if missing:
        global_errors.append(f'missing {len(missing)} of 198 canonical job results')

    question_rows = {}
    for index in range(TOTAL):
        job = jobs[index] if index < len(jobs) else None
        expected_round = index // (2 * PER_CELL) + 1
        within_round = index % (2 * PER_CELL)
        ordered_systems = SYSTEMS if expected_round % 2 else tuple(reversed(SYSTEMS))
        expected_system = ordered_systems[within_round // PER_CELL]
        expected_task_index = within_round % PER_CELL + 1
        expected_job = {
            'round': expected_round,
            'system': expected_system,
            'task_index': expected_task_index,
        }
        if not isinstance(job, dict):
            global_errors.append(f'job manifest entry {index} invalid')
            continue
        job_errors = []
        if (job.get('round') != expected_job['round'] or job.get('system') != expected_job['system']
                or job.get('task_index') != expected_job['task_index']
                or job.get('task_label') != labels[expected_task_index - 1]
                or job.get('answer_label') != f'q{expected_task_index:03d}'):
            job_errors.append('job order/key differs from frozen 198-job protocol')
        task = task_by_label.get(job.get('task_label'))
        context = context_by_system.get(job.get('system'), {}).get(job.get('task_label'))
        if task is None or context is None:
            job_errors.append('job task/context label is not in frozen scoring inputs')
        prompt_rel = job.get('prompt')
        if not isinstance(prompt_rel, str) or not re.fullmatch(
                rf'prompts/round-{expected_round}/{re.escape(expected_system)}/{expected_task_index:02d}-q{expected_task_index:03d}\.json', prompt_rel):
            job_errors.append('prompt path does not match exact frozen job slot')
        else:
            prompt_path = base / prompt_rel
            try:
                if not _inside(prompt_path, base) or sha256(prompt_path) != job.get('prompt_sha256'):
                    job_errors.append('original prompt SHA mismatch')
            except OSError:
                job_errors.append('original prompt missing or unreadable')
        path = replacements.get(index, results_dir / f'job-{index:03d}.json')
        answer = None
        usage = None
        elapsed = None
        result_file_sha = None
        if path.is_file() and not path.is_symlink():
            try:
                result_file_sha = sha256(path)
                record = _read(path)
                if not isinstance(record, dict):
                    raise ValueError('result record must be an object')
                if record.get('job_index') != index or record.get('job') != job:
                    job_errors.append('result job/index differs from exact manifest slot')
                if record.get('prepared_sha256') != prepared_sha:
                    job_errors.append('prepared SHA mismatch')
                if record.get('harness_version') != HARNESS_VERSION or record.get('declared_model') != 'gpt-6.1-sol':
                    job_errors.append('model or CLI version mismatch')
                command = record.get('command')
                if not isinstance(command, list) or not command or not isinstance(command[0], str):
                    job_errors.append('native command missing')
                else:
                    binary = Path(command[0])
                    if (not binary.is_absolute() or '..' in binary.parts or binary.name.lower() != 'codex.exe'):
                        job_errors.append('native executable path must be absolute codex.exe without traversal')
                    else:
                        try:
                            checked_input(binary)
                            binary_key = str(binary)
                            if binary_key not in verified_native_paths:
                                verified_native_paths[binary_key] = verify_native_runtime(binary, prepared)
                            if verified_native_paths[binary_key] != runtime_hashes:
                                job_errors.append('on-disk native runtime differs from prepared pin')
                        except (OSError, ValueError, AssertionError):
                            job_errors.append('on-disk native runtime failed byte-hash verification')
                    if command != _expected_command(binary, base):
                        job_errors.append('native command differs from the exact frozen invocation vector')
                if record.get('exit_code') != 0 or type(record.get('exit_code')) is not int:
                    job_errors.append('native process exit code is not zero')
                if record.get('input_sha256') != base_input_hashes:
                    job_errors.append('prepared protocol/input SHA mismatch')
                try:
                    normalized_sources = _normalize_runner_sources(record.get('runner_source_sha256'))
                except ValueError as error:
                    job_errors.append(str(error))
                    normalized_sources = None
                if normalized_sources != runner_sources:
                    job_errors.append('model runner/helper source SHA mismatch')
                if record.get('runtime_sha256') != runtime_hashes:
                    job_errors.append('frozen CLI/CodeModeHost runtime SHA mismatch')
                if record.get('input_unchanged') is not True:
                    job_errors.append('frozen input unchanged receipt missing/false')
                if record.get('actual_tool_calls') not in (None, []):
                    job_errors.append('unexpected tool call reported in result')
                parsed = record.get('parsed')
                if not isinstance(parsed, dict):
                    raise ValueError('parsed native result missing')
                answer, usage = _event_answer(parsed, job.get('answer_label'))
                if task is None:
                    raise ValueError('task label unavailable for remapping')
                mapped = map_opaque_answer_label(answer, job['answer_label'], task['label'])
                if context is None:
                    raise ValueError('frozen task context unavailable')
                quality = score_one(mapped, task, context)
                elapsed = record.get('elapsed_seconds')
                if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
                    job_errors.append('model invocation elapsed time missing/invalid')
                    elapsed = None
                # cached input is a subset; retain native reported values, do not relabel as independent knowledge/tools tokens.
                question_rows[index] = {
                    'job_index': index,
                    'round': job['round'],
                    'system': job['system'],
                    'task_label': job['task_label'],
                    'prepared_sha256': record.get('prepared_sha256'),
                    'harness_version': record.get('harness_version'),
                    'runtime_sha256': record.get('runtime_sha256'),
                    'runner_source_sha256': record.get('runner_source_sha256'),
                    'input_sha256': record.get('input_sha256'),
                    'prompt_sha256': job['prompt_sha256'],
                    'result_sha256': result_file_sha,
                    'recomputed_correct': bool(quality['passed']),
                    'mapped_answer': mapped,
                    'score_errors': quality.get('errors', []),
                    'usage': dict(usage),
                    'elapsed_seconds_model_invocation_only': elapsed,
                    'errors': list(job_errors),
                }
            except (OSError, ValueError, TypeError, KeyError, EvaluationError) as error:
                job_errors.append(str(error) or type(error).__name__)
        else:
            job_errors.append('canonical result file missing')
        key = (job.get('round'), job.get('system'))
        cell = cells.get(key)
        if cell is None:
            global_errors.append(f'unknown result cell for job {index}')
            continue
        row = question_rows.get(index) or {
            'job_index': index, 'round': job.get('round'), 'system': job.get('system'),
            'task_label': job.get('task_label'), 'prompt_sha256': job.get('prompt_sha256'),
            'result_sha256': result_file_sha, 'recomputed_correct': False,
            'usage': None, 'elapsed_seconds_model_invocation_only': None, 'errors': list(job_errors),
        }
        if job_errors:
            if isinstance(row.get('usage'), dict):
                row['reported_usage_untrusted'] = row['usage']
            row['usage'] = None
            row['elapsed_seconds_model_invocation_only'] = None
            cell['structurally_valid'] = False
            cell['errors'].append({'job_index': index, 'errors': list(job_errors)})
            cell['_answers'].append(None)
        else:
            cell['valid_records'] += 1
            cell['correct'] += int(row['recomputed_correct'])
            # Reconstitute evaluator-private labels for independent helper cross-check.
            cell['_answers'].append(mapped)
        cell['questions'].append(row)

    if global_errors:
        for cell in cells.values():
            cell['structurally_valid'] = False
            cell['errors'].append({'global': list(global_errors)})
    # A malformed/missing record invalidates its whole 33-task cell; retain the fixed denominator.
    for key, cell in cells.items():
        if len(cell['questions']) != PER_CELL or not cell['structurally_valid']:
            cell['structurally_valid'] = False
            cell['correct'] = 0
        task_order = [task for task in tasks]
        system_contexts = contexts[key[1]]
        helper = score_round(cell['_answers'], task_order, system_contexts)
        expected_helper_correct = helper['correct'] if cell['structurally_valid'] else 0
        if cell['structurally_valid'] and expected_helper_correct != cell['correct']:
            cell['structurally_valid'] = False
            cell['correct'] = 0
            cell['errors'].append({'crosscheck': 'score_round differs from per-question recomputation'})
        cell['helper_score_round_correct'] = helper['correct']
        cell['relative_correct_pp_vs_baseline'] = None

    for round_number in ROUNDS:
        baseline = cells[(round_number, SYSTEMS[0])]
        kce = cells[(round_number, SYSTEMS[1])]
        if baseline['structurally_valid'] and kce['structurally_valid']:
            kce['relative_correct_pp_vs_baseline'] = 100.0 * (baseline['correct'] - kce['correct']) / PER_CELL
        else:
            baseline['relative_correct_pp_vs_baseline'] = None
            kce['relative_correct_pp_vs_baseline'] = None

    # The helper's aggregate boolean means every answer is correct; it is diagnostic only,
    # and is deliberately not used as the <=5pp relative-quality gate.
    all_runs = [
        {'round': key[0], 'system': key[1], 'answers': cell['_answers'], 'input_sha256': base_input_hashes}
        for key, cell in cells.items()
    ]
    helper_runs = score_runs(all_runs, tasks, contexts, base_input_hashes)
    for cell in cells.values():
        cell.pop('_answers')
    usage_summary = {}
    for system in SYSTEMS:
        rows = [row for cell in cells.values() if cell['system'] == system for row in cell['questions']]
        valid_usage = [row['usage'] for row in rows if isinstance(row.get('usage'), dict)]
        elapsed = [row['elapsed_seconds_model_invocation_only'] for row in rows
                   if isinstance(row.get('elapsed_seconds_model_invocation_only'), (int, float))]
        if len(valid_usage) != TOTAL // len(SYSTEMS) or len(elapsed) != TOTAL // len(SYSTEMS):
            usage_summary[system] = {
                'reported_cli_usage': valid_usage,
                'sums': None,
                'medians': None,
                'elapsed_seconds_model_invocation_only_median': _median(elapsed),
                'status': 'incomplete_or_invalid; no missing values filled with zero',
            }
        else:
            usage_summary[system] = {
                'reported_cli_usage': valid_usage,
                'sums': {name: sum(row[name] for row in valid_usage)
                         for name in ('input_tokens', 'cached_input_tokens', 'output_tokens')},
                'medians': {name: statistics.median(row[name] for row in valid_usage)
                            for name in ('input_tokens', 'cached_input_tokens', 'output_tokens')},
                'elapsed_seconds_model_invocation_only_median': _median(elapsed),
                'status': 'CLI aggregate usage only; not knowledge-plus-tools attribution',
            }
    complete = not missing and not global_errors and all(
        cell['structurally_valid'] and len(cell['questions']) == PER_CELL
        for cell in cells.values())
    gaps = [cells[(round_number, SYSTEMS[1])]['relative_correct_pp_vs_baseline'] for round_number in ROUNDS]
    all_quality_valid = complete and all(value is not None and value <= 5.0 for value in gaps)
    quality_status = 'Not tested' if not complete else ('Pass' if all_quality_valid else 'Fail')
    report = {
        'task': 'KCE-014',
        'prepared_sha256': prepared_sha,
        'prepared_source_manifest_sha256': prepared_sha,
        'expected_harness_version': HARNESS_VERSION,
        'native_runtime_sha256': runtime_hashes,
        'fixed_jobs': TOTAL,
        'native_attempts_including_quota_interruptions': TOTAL + len(interruptions) if not missing else None,
        'operational_interruptions': interruptions,
        'recovery_map_sha256': recovery_map_sha,
        'operational_scope': 'quota-only failed attempts retained; pauses and order changes preclude treating invocation medians as uninterrupted end-to-end latency',
        'complete': complete,
        'missing_results': missing,
        'global_errors': global_errors,
        'cells': [cells[(r, s)] for r in ROUNDS for s in SYSTEMS],
        'score_runs_helper_all_correct_diagnostic_only': helper_runs,
        'usage': usage_summary,
        'composer_calls': None,
        'composer_overhead': 'Not tested; no Composer invocation in these single-task CLI runs',
        'elapsed_scope': 'model invocation only; excludes prevalidation, retrieval, Composer, and end-to-end orchestration',
        'human_review': 'Not tested; principal agent must independently inspect individual question evidence',
        'narrow_deterministic_grounding_relative_quality': {
            'status': quality_status,
            'threshold': 'KCE quick correct count may trail bm_full_read by at most 5 percentage points in every round',
            'rounds': 3,
            'relative_correct_pp_vs_baseline_by_round': {
                str(round_number): cells[(round_number, SYSTEMS[1])]['relative_correct_pp_vs_baseline']
                for round_number in ROUNDS
            },
            'denominator_per_cell': PER_CELL,
            'scope': 'synthetic exact-ID/source-quote deterministic scoring only',
            'automatically_passes_A06_A12_G1_G2': False,
        },
        'require_complete': require_complete,
        'limitations': [
            'raw CLI usage is not isolated knowledge-plus-tools token attribution',
            'cached_input_tokens is included as reported and is already part of input_tokens',
            'no estimate is used for missing or invalid usage',
            'quality values are deterministic source-grounding checks, not general model task quality',
            'human review remains required and is not inferred from helper pass booleans',
        ],
    }
    if require_complete and not complete:
        report['aggregate_status'] = 'incomplete; fixed 198 denominator retained; invalid cells score zero'
    else:
        report['aggregate_status'] = 'complete' if complete else 'partial; fixed 198 denominator retained'
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture')
    parser.add_argument('--prepared-sha', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--allow-partial', action='store_true')
    parser.add_argument('--recovery-map')
    parser.add_argument('--recovery-map-sha')
    args = parser.parse_args(argv)
    output = Path(args.output).absolute()
    expected_parent = ROOT / 'docs/evidence'
    if output.parent != expected_parent or output.exists() or output.is_symlink():
        raise SystemExit('output must be one new direct child of docs/evidence')
    try:
        report = aggregate(args.fixture, args.prepared_sha, require_complete=not args.allow_partial,
                           recovery_map_path=args.recovery_map, recovery_map_sha=args.recovery_map_sha)
    except (OSError, ValueError, TypeError, KeyError, AssertionError, EvaluationError) as error:
        report = {
            'task': 'KCE-014', 'prepared_sha256': args.prepared_sha,
            'complete': False, 'fixed_jobs': TOTAL, 'valid_questions': 0,
            'aggregate_status': 'preflight failed; no score inferred',
            'error': str(error) or type(error).__name__,
            'human_review': 'Not tested', 'A06_A12_G1_G2_automatic_pass': False,
        }
    with output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({'output': str(output), 'complete': report.get('complete', False),
                      'aggregate_status': report.get('aggregate_status')}, ensure_ascii=False))
    return 0 if report.get('complete') else 1


if __name__ == '__main__':
    raise SystemExit(main())
