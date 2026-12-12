"""主agent显式恢复单个quota且无答案槽；不改冻结入口、不覆盖原始失败。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from g0_run import ENV
from kce014_quality_model_job import (
    ROOT, HARNESS_VERSION, checked, relative, strict_json, verify_prepared,
    verify_native_runtime, parse_result, score_one, validate_benchmark, write_new, sha,
)
from kce014_quality_aggregate import _expected_command, _normalize_runner_sources


def quota_without_answer(record):
    """仅原生额度失败可恢复；有答案、usage、工具或任何item事件都拒绝。"""
    parsed = record.get('parsed', {})
    events = parsed.get('events')
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        return False
    kinds = [event.get('type') for event in events]
    if kinds != ['thread.started', 'turn.started', 'error', 'turn.failed']:
        return False
    message = events[2].get('message')
    return (type(record.get('exit_code')) is int and record['exit_code'] == 1
            and record.get('input_unchanged') is True
            and parsed.get('answer') is None and parsed.get('usage') == []
            and parsed.get('native_complete') is False and parsed.get('unexpected_tools') == []
            and parsed.get('errors') == [events[2], events[3]]
            and isinstance(message, str) and 'usage limit' in message and 'try again at' in message
            and events[3].get('error', {}).get('message') == message)


def verify_quota_receipt(receipt, failure_sha, now):
    if receipt.get('source_sha256') != failure_sha:
        raise ValueError('quota receipt does not bind original failure')
    reset = datetime.fromisoformat(receipt['reset_at_interpreted'])
    observed = datetime.fromisoformat(receipt['original_observed_at'])
    if reset.tzinfo is None or observed.tzinfo is None or now.tzinfo is None:
        raise ValueError('explicit reset/observation timezone required')
    if not observed < reset <= now:
        raise ValueError('actual observed reset must have passed; never guess a five-hour delay')
    return reset


def run_native(command, prompt, environment, started_path, *, factory=subprocess.Popen):
    """仅拥有本次root PID；任一启动后错误有界清理，不声称子树已认证。"""
    process, stdout, stderr, exit_code = None, '', '', -2
    lifecycle = dict(root_exit_confirmed=False, process_tree_cleanup_certified=False, errors=[])
    def as_text(value):
        return value.decode('utf-8', 'replace') if isinstance(value, bytes) else (value or '')
    try:
        process = factory(command, cwd=ROOT, env=environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='strict')
        write_new(started_path, dict(native_pid=process.pid, observed_at=datetime.now(timezone.utc).isoformat()))
        try:
            stdout, stderr = process.communicate(prompt, timeout=240)
            exit_code = process.returncode
        except subprocess.TimeoutExpired as timed:
            stdout, stderr = as_text(timed.stdout), as_text(timed.stderr)
            exit_code = -1
            lifecycle['errors'].append('native_timeout')
            process.kill()
            try:
                stdout, stderr = process.communicate(timeout=10)
            except subprocess.TimeoutExpired as pending:
                stdout, stderr = as_text(pending.stdout), as_text(pending.stderr)
                lifecycle['errors'].append('pipe_timeout_after_root_kill')
    except Exception as error:
        exit_code = -2
        lifecycle['errors'].append(type(error).__name__)
    finally:
        if process is not None:
            try:
                if process.poll() is None:
                    process.kill()
            except Exception as error:
                lifecycle['errors'].append('root_kill_' + type(error).__name__)
            # Windows的communicate reader可能仍持有TextIO锁；异常后同步close没有时间边界。
            # 保留未认证句柄，先落失败回执；不在这里等待/管理未知子树。
            lifecycle['pipes_left_open_due_to_failure'] = bool(lifecycle['errors'])
            if not lifecycle['errors']:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception as error:
                            lifecycle['errors'].append('pipe_close_' + type(error).__name__)
            try:
                process.wait(timeout=10)
                lifecycle['root_exit_confirmed'] = process.poll() is not None
            except Exception as error:
                lifecycle['errors'].append('root_wait_' + type(error).__name__)
        if lifecycle['errors']:
            stderr = as_text(stderr) + '\nnative lifecycle failure; root cleanup bounded; process-tree cleanup not certified; no retry'
            if exit_code == 0:
                exit_code = -2
    return process.pid if process is not None else None, exit_code, as_text(stdout), as_text(stderr), lifecycle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture')
    parser.add_argument('--job-index', type=int, required=True)
    parser.add_argument('--prepared-sha', required=True)
    parser.add_argument('--failure-sha', required=True)
    parser.add_argument('--quota-receipt', required=True)
    parser.add_argument('--quota-receipt-sha', required=True)
    args = parser.parse_args()
    for value in (args.prepared_sha, args.failure_sha, args.quota_receipt_sha):
        if not re.fullmatch('[0-9a-f]{64}', value):
            raise ValueError('external SHA required')
    base = checked(Path(args.fixture).absolute())
    assert base.parent == ROOT / 'runtime/kce014' and base.name.startswith('quality-independent-')
    assert 0 <= args.job_index < 198
    prepared = verify_prepared(base, args.prepared_sha)
    original_path = checked(base / 'results' / f'job-{args.job_index:03d}.json')
    if sha(original_path) != args.failure_sha:
        raise ValueError('original failure differs from external trusted SHA')
    original = strict_json(original_path.read_text(encoding='utf-8'))
    if not quota_without_answer(original):
        raise ValueError('only a quota interruption with no answer/usage/item activity can be recovered')
    receipt_path = checked(Path(args.quota_receipt).absolute())
    assert receipt_path.is_relative_to(ROOT / 'runtime')
    if sha(receipt_path) != args.quota_receipt_sha:
        raise ValueError('quota receipt SHA differs from external trust')
    receipt = strict_json(receipt_path.read_text(encoding='utf-8'))
    if (receipt.get('original_observed_at') != original.get('completed_at')
            or receipt.get('platform_message') != original['parsed']['events'][2]['message']):
        raise ValueError('quota receipt time/message differs from original native record')
    verify_quota_receipt(receipt, args.failure_sha, datetime.now(timezone.utc))
    jobs = strict_json((base / 'jobs.json').read_text(encoding='utf-8'))['jobs']
    job = jobs[args.job_index]
    if original['job_index'] != args.job_index or original['job'] != job:
        raise ValueError('original failure is not exact frozen job')
    inputs = {name: sha(base / name) for name in ('protocol.json', 'jobs.json', 'scoring.json', 'answer-schema.json')}
    expected_sources = {name: sha(ROOT / name) for name in (
        'docs/evidence/kce014_quality_model_job.py', 'docs/evidence/kce014_quality_independent.py')}
    if (original['prepared_sha256'] != args.prepared_sha or original['input_sha256'] != inputs
            or _normalize_runner_sources(original['runner_source_sha256']) != expected_sources):
        raise ValueError('original frozen input/runner bindings mismatch')
    command = original['command']
    binary = checked(Path(command[0]))
    if not binary.is_absolute() or binary.name.lower() != 'codex.exe' or command != _expected_command(binary, base):
        raise ValueError('exact original native command required')
    runtime_hashes = verify_native_runtime(binary, prepared)
    if original['runtime_sha256'] != runtime_hashes:
        raise ValueError('runtime differs from original attempt')
    validated = validate_benchmark(ROOT / 'runtime/kce014/authority-full-eval-20261205T142339/benchmark-full-snapshot-20261205.json')
    protocol = strict_json((base / 'protocol.json').read_text(encoding='utf-8'))
    scoring = strict_json((base / 'scoring.json').read_text(encoding='utf-8'))
    assert protocol['inputs_sha256'] == scoring['input_sha256'] == validated['hashes']
    assert scoring['tasks'] == validated['tasks'] and scoring['contexts'] == validated['contexts']
    policy = strict_json((validated['fixture'] / 'deployment.harness.json').read_text(encoding='utf-8'))
    assert policy['capability_policy']['allowed_model_providers'] == ['openai']
    prompt = checked(base / relative(job['prompt']))
    assert sha(prompt) == job['prompt_sha256']
    task = next(task for task in scoring['tasks'] if task['label'] == job['task_label'])
    context = next(row for row in scoring['contexts'][job['system']] if row['label'] == job['task_label'])
    driver_sources = {str(Path(__file__).relative_to(ROOT)): sha(__file__),
        'docs/evidence/kce014_quality_aggregate.py': sha(ROOT / 'docs/evidence/kce014_quality_aggregate.py')}
    # 一个原槽只允许一个显式恢复目录；有attempt即停，绝不自动重试。
    output_dir = ROOT / 'runtime/kce014' / f'quality-recovery-{base.name}-{args.job_index:03d}'
    output_dir.mkdir(exist_ok=False)
    write_new(output_dir / 'authorization.json', dict(original_failure_sha256=args.failure_sha,
        quota_receipt_sha256=args.quota_receipt_sha, prepared_sha256=args.prepared_sha,
        source_fixture=str(base), job_index=args.job_index, command=command,
        driver_source_sha256=driver_sources, scope='one operator-directed quota-only recovery; never overwrite original'))
    version = subprocess.check_output([str(binary), '--version'], cwd=ROOT, env=ENV,
                                      text=True, encoding='utf-8').strip()
    assert version == HARNESS_VERSION == prepared['harness_version'] == original['harness_version']
    environment = dict(ENV)
    environment.update({key: value for key, value in os.environ.items()
                        if key.upper() in {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'}})
    started = time.perf_counter()
    native_pid, exit_code, stdout, stderr, lifecycle = run_native(
        command, prompt.read_text(encoding='utf-8'), environment, output_dir / 'started.json')
    try:
        parsed = parse_result(stdout, job['answer_label'])
    except (ValueError, TypeError, KeyError):
        parsed = dict(native_complete=False, events=[], raw_native_stdout=stdout, answer=None,
                      answer_error='native event stream invalid', usage=[], errors=[], unexpected_tools=[])
    mapped = dict(parsed['answer'], label=job['task_label']) if parsed['answer'] is not None else None
    quality = score_one(mapped, task, context)
    verification_errors = []
    try:
        unchanged = (sha(original_path) == args.failure_sha and sha(receipt_path) == args.quota_receipt_sha
                     and all(sha(base / name) == digest for name, digest in inputs.items())
                     and all(sha(ROOT / name) == digest for name, digest in expected_sources.items())
                     and all(sha(ROOT / name) == digest for name, digest in driver_sources.items())
                     and sha(prompt) == job['prompt_sha256'])
        verify_prepared(base, args.prepared_sha)
    except Exception as error:
        unchanged = False
        verification_errors.append(type(error).__name__)
    record = dict(completed_at=datetime.now(timezone.utc).isoformat(), job_index=args.job_index, job=job,
        command=command, declared_model='gpt-6.1-sol', harness_version=version,
        exit_code=exit_code, native_pid=native_pid, native_lifecycle=lifecycle,
        postverification_errors=verification_errors, prepared_sha256=args.prepared_sha,
        runtime_sha256=runtime_hashes, elapsed_seconds=time.perf_counter()-started,
        parsed=parsed, mapped_answer=mapped, quality=quality, stderr=stderr,
        input_sha256=inputs, input_unchanged=unchanged,
        runner_source_sha256=expected_sources, recovery_driver_source_sha256=driver_sources,
        recovery=dict(original_failure_sha256=args.failure_sha, quota_receipt_sha256=args.quota_receipt_sha,
                      quota_receipt=str(receipt_path), original_failure=str(original_path),
                      operational_order_deviation=True, unchanged_command_prompt_cwd=True),
        scope='Explicit quota-only recovery; frozen original runner hashes are contract references, actual execution uses recovery driver. '
              'One extra failed attempt and pause/order deviation must remain in final report; no A12 Token/latency acceptance.')
    path = output_dir / 'result.json'
    write_new(path, record)
    print(json.dumps(dict(result=str(path), sha256=sha(path), native_complete=parsed['native_complete'],
                         quality_passed=quality['passed'], input_unchanged=unchanged)), flush=True)
    raise SystemExit(0 if exit_code == 0 and parsed['native_complete'] and unchanged else 1)


if __name__ == '__main__':
    main()
