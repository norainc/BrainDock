"""单次执行一个冻结的合成质量任务；无自动重试、无后台批量续跑。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
from g0_run import ENV
from kce014_full_authority_import import checked, relative
from kce014_quality_independent import HARNESS_VERSION, score_one, validate_benchmark


def strict_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('nonfinite JSON')
        return number
    return json.loads(text, object_pairs_hook=pairs, parse_float=finite_float,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def parse_result(stdout, answer_label):
    events = [strict_json(line) for line in stdout.splitlines() if line.strip()]
    if any(not isinstance(event, dict) for event in events):
        raise ValueError('invalid native event')
    for event in events:
        if not isinstance(event.get('type'), str):
            raise ValueError('native event type required')
        if event['type'].startswith('item.') and (not isinstance(event.get('item'), dict)
                or not isinstance(event['item'].get('type'), str)):
            raise ValueError('invalid native item shape')
    items = [event['item'] for event in events if event.get('type') == 'item.completed']
    observed_items = [event['item'] for event in events if event.get('type', '').startswith('item.') and 'item' in event]
    unexpected = [item for item in observed_items if item.get('type') not in {'agent_message', 'reasoning'}]
    turns = [event for event in events if event.get('type') == 'turn.completed']
    errors = [event for event in events if event.get('type') in {'error', 'turn.failed'}]
    usages = [event.get('usage') for event in turns]
    usage_valid = len(usages) == 1 and isinstance(usages[0], dict)
    if usage_valid:
        usage = usages[0]
        usage_valid = all(type(usage.get(name)) is int and usage[name] >= 0
                          for name in ('input_tokens', 'cached_input_tokens', 'output_tokens'))
        usage_valid = usage_valid and usage['input_tokens'] > 0 and usage['cached_input_tokens'] <= usage['input_tokens']
    messages = [item.get('text') for item in items if item.get('type') == 'agent_message']
    answer, answer_error = None, None
    try:
        if len(messages) != 1 or not isinstance(messages[0], str):
            raise ValueError('one final JSON answer required')
        answer = strict_json(messages[0])
        if not isinstance(answer, dict) or answer.get('label') != answer_label:
            raise ValueError('opaque answer label mismatch')
    except (ValueError, TypeError):
        answer, answer_error = None, 'invalid final answer or opaque label'
    return dict(events=events, unexpected_tools=unexpected, errors=errors, usage=usages,
                native_complete=len(turns) == 1 and not errors and not unexpected and usage_valid,
                answer=answer, answer_error=answer_error)


def sha(path):
    return hashlib.sha256(checked(path).read_bytes()).hexdigest()


def write_new(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def verify_prepared(base, expected_sha):
    """摘要由主agent在规范包独立核验后从包外显式传入，不能信包自报。"""
    if not re.fullmatch('[0-9a-f]{64}', expected_sha):
        raise ValueError('externally trusted prepared SHA required')
    path = checked(base/'prepared-manifest.json')
    if path.stat().st_size > 256*1024 or sha(path) != expected_sha:
        raise ValueError('prepared manifest differs from external trusted SHA')
    manifest = strict_json(path.read_text(encoding='utf-8'))
    inputs = manifest['input_files']
    if not isinstance(inputs, dict) or not 1 <= len(inputs) <= 256:
        raise ValueError('prepared file manifest invalid')
    for name, expected in inputs.items():
        target = checked(base/relative(name))
        if (not target.is_relative_to(base) or target.stat().st_size > 8*1024*1024
                or sha(target) != expected):
            raise ValueError('frozen prepared input changed')
    pending, actual = [base], set()
    while pending:
        for child in pending.pop().iterdir():
            checked(child)
            if child == base/'results':
                if not child.is_dir():
                    raise ValueError('results must be a directory')
                continue
            if child.is_dir():
                pending.append(child)
            elif child.name != 'prepared-manifest.json' or child.parent != base:
                actual.add(child.relative_to(base).as_posix())
    if actual != set(inputs):
        raise ValueError('prepared complete file set changed')
    for name, expected in manifest['source_files'].items():
        if sha(ROOT/relative(name)) != expected:
            raise ValueError('frozen evaluation runner source changed')
    return manifest


def verify_native_runtime(binary, prepared):
    expected = prepared.get('harness_runtime_sha256')
    if not isinstance(expected, dict) or set(expected) != {'codex.exe', 'codex-code-mode-host.exe'}:
        raise ValueError('complete frozen native runtime required')
    actual = {}
    for name, wanted in expected.items():
        path = checked(binary.parent/name)
        value = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024*1024), b''):
                value.update(block)
        if value.hexdigest() != wanted:
            raise ValueError('frozen native runtime component changed')
        actual[name] = value.hexdigest()
    return actual


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('fixture')
    parser.add_argument('--job-index', type=int, required=True)
    parser.add_argument('--prepared-sha', required=True)
    args = parser.parse_args()
    base = checked(Path(args.fixture).absolute())
    assert base.parent == ROOT / 'runtime/kce014' and base.name.startswith('quality-independent-')
    assert 0 <= args.job_index < 198
    prepared = verify_prepared(base, args.prepared_sha)
    inputs = {name: sha(base / name) for name in ('protocol.json', 'jobs.json', 'scoring.json', 'answer-schema.json')}
    protocol = strict_json((base / 'protocol.json').read_text(encoding='utf-8'))
    scoring = strict_json((base / 'scoring.json').read_text(encoding='utf-8'))
    manifest = strict_json((base / 'jobs.json').read_text(encoding='utf-8'))
    assert protocol['model'] == 'gpt-6.1-sol' and protocol['expected_harness_version'] == HARNESS_VERSION
    assert protocol['total_independent_jobs'] == manifest['count'] == len(manifest['jobs']) == 198
    assert sha(base / 'protocol.json') == scoring['protocol_sha256']
    assert sha(base / 'answer-schema.json') == scoring['answer_schema_sha256']
    benchmark = ROOT / 'runtime/kce014/authority-full-eval-20261205T142339/benchmark-full-snapshot-20261205.json'
    validated = validate_benchmark(benchmark)
    assert protocol['inputs_sha256'] == scoring['input_sha256'] == validated['hashes']
    assert scoring['tasks'] == validated['tasks'] and scoring['contexts'] == validated['contexts']
    policy = strict_json((validated['fixture'] / 'deployment.harness.json').read_text(encoding='utf-8'))
    assert policy['capability_policy']['allowed_model_providers'] == ['openai']
    job = manifest['jobs'][args.job_index]
    prompt = checked(base / relative(job['prompt']))
    assert prompt.is_relative_to(base) and sha(prompt) == job['prompt_sha256']
    assert isinstance(job['answer_label'], str) and job['answer_label'].startswith('q')
    task = next(task for task in scoring['tasks'] if task['label'] == job['task_label'])
    context = next(row for row in scoring['contexts'][job['system']] if row['label'] == job['task_label'])
    result_dir = base / 'results'
    result_dir.mkdir(exist_ok=True)
    checked(result_dir)
    name = f"job-{args.job_index:03d}"
    assert not (result_dir / (name+'.json')).exists() and not (result_dir / (name+'-attempt.json')).exists()
    binary = Path(shutil.which('codex'))
    assert binary.suffix.lower() == '.exe'  # 直接执行原生binary，不经过cmd/PowerShell启动器。
    runtime_hashes = verify_native_runtime(binary, prepared)
    assert runtime_hashes['codex.exe'] == prepared['harness_executable_sha256'], 'frozen Harness binary changed'
    version = subprocess.check_output([str(binary), '--version'], cwd=ROOT, env=ENV, text=True, encoding='utf-8').strip()
    assert version == HARNESS_VERSION == prepared['harness_version'], 'Harness version changed; freeze a new evaluation before model calls'
    command = [str(binary), '--no-daemon', 'exec', '--ignore-user-config', '--ephemeral', '--skip-git-repo-check',
        '--sandbox', 'read-only', '--json', '--model', 'gpt-6.1-sol', '--cd', str(checked(base/'consumer')),
        '--disable', 'apps', '--disable', 'shell_tool', '--disable', 'multi_agent', '--disable', 'multi_agent_v2',
        '--disable', 'view_image', '--disable', 'image_generation', '--disable', 'goals',
        '-c', 'model_reasoning_effort="medium"', '-c', 'web_search="disabled"',
        '-c', 'analytics.enabled=false', '-c', 'otel.exporter="none"',
        '--output-schema', str(base/'answer-schema.json'), '-']
    author_inputs = {str(Path(__file__).relative_to(ROOT)): sha(Path(__file__)),
                     'docs/evidence/kce014_quality_independent.py': sha(ROOT/'docs/evidence/kce014_quality_independent.py')}
    write_new(result_dir/(name+'-attempt.json'), dict(started_at=datetime.now(timezone.utc).isoformat(), job=job,
        harness_version=version, executable_sha256=runtime_hashes['codex.exe'], runtime_sha256=runtime_hashes,
        input_sha256=inputs, runner_source_sha256=author_inputs,
        scope='one authorized public synthetic task; never auto-retry an existing attempt'))
    started = time.perf_counter()
    environment = dict(ENV)
    environment.update({key: value for key, value in os.environ.items()
                        if key.upper() in {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'}})
    native_pid, process = None, None
    try:
        process = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='strict')
        native_pid = process.pid
        write_new(result_dir/(name+'-started.json'), dict(native_pid=native_pid,
            observed_at=datetime.now(timezone.utc).isoformat(), executable=str(binary)))
        try:
            stdout, stderr = process.communicate(prompt.read_text(encoding='utf-8'), timeout=240)
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                stdout, stderr = process.communicate(timeout=10)
            except subprocess.TimeoutExpired as pending:
                stdout, stderr = pending.stdout or '', pending.stderr or ''
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
                process.wait(timeout=10)
                if isinstance(stdout, bytes):
                    stdout = stdout.decode('utf-8', 'replace')
                if isinstance(stderr, bytes):
                    stderr = stderr.decode('utf-8', 'replace')
            exit_code = -1
            stderr += '\nnative model timeout; root PID stopped; process-tree cleanup not certified; no retry'
    except (OSError, UnicodeError) as error:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        exit_code, stdout, stderr = -2, '', 'native process failed: '+type(error).__name__
    try:
        parsed = parse_result(stdout, job['answer_label'])
    except (ValueError, TypeError, KeyError):
        parsed = dict(native_complete=False, events=[], raw_native_stdout=stdout, answer=None,
                      answer_error='native event stream invalid', usage=[], errors=[], unexpected_tools=[])
    mapped = dict(parsed['answer'], label=job['task_label']) if parsed['answer'] is not None else None
    quality = score_one(mapped, task, context)
    unchanged = all(sha(base/name) == value for name, value in inputs.items()) and sha(prompt) == job['prompt_sha256']
    unchanged = unchanged and all(sha(ROOT/name) == value for name, value in author_inputs.items())
    record = dict(completed_at=datetime.now(timezone.utc).isoformat(), job_index=args.job_index, job=job,
        command=command, declared_model='gpt-6.1-sol', harness_version=version, exit_code=exit_code,
        native_pid=native_pid, prepared_sha256=args.prepared_sha, runtime_sha256=runtime_hashes,
        elapsed_seconds=time.perf_counter()-started, parsed=parsed, mapped_answer=mapped, quality=quality,
        stderr=stderr, input_sha256=inputs, input_unchanged=unchanged, runner_source_sha256=author_inputs,
        scope='independent synthetic retrieval grounding only; CLI total usage is not isolated knowledge+tools Token; no A12/G2 pass')
    write_new(result_dir/(name+'.json'), record)
    print(json.dumps(dict(job_index=args.job_index, round=job['round'], system=job['system'],
        exit_code=exit_code, native_complete=parsed['native_complete'], quality_passed=quality['passed'],
        input_unchanged=unchanged), ensure_ascii=False), flush=True)
    raise SystemExit(0 if exit_code == 0 and parsed['native_complete'] and unchanged else 1)


if __name__ == '__main__':
    main()
