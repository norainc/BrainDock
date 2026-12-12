"""单题原生模型回执的合成负测；不调用模型。"""
import json
import hashlib
from pathlib import Path
import tempfile
import kce014_quality_model_job as job_module
from kce014_quality_model_job import ROOT, parse_result, strict_json, verify_prepared


def stream(extra=(), usage=None, label='q001'):
    answer = dict(label=label, ids=[], quotes=[], abstain=True, conflict=False)
    rows = [*extra, dict(type='item.completed', item=dict(type='agent_message', text=json.dumps(answer))),
            dict(type='turn.completed', usage=usage if usage is not None else
                 dict(input_tokens=100, cached_input_tokens=80, output_tokens=10))]
    return '\n'.join(json.dumps(row) for row in rows)


def main():
    assert hasattr(job_module, 'verify_native_runtime'), 'all native runtime components need pre-execution hash checks'
    with tempfile.TemporaryDirectory(dir=ROOT/'runtime', prefix='quality-native-') as name:
        base = Path(name)
        binaries = {'codex.exe': b'SYNTHETIC_CLI', 'codex-code-mode-host.exe': b'SYNTHETIC_HOST'}
        expected = {}
        for filename, raw in binaries.items():
            (base/filename).write_bytes(raw)
            expected[filename] = hashlib.sha256(raw).hexdigest()
        prepared = dict(harness_runtime_sha256=expected)
        assert job_module.verify_native_runtime(base/'codex.exe', prepared) == expected
        (base/'codex-code-mode-host.exe').write_bytes(b'CHANGED_SYNTHETIC_HOST')
        try:
            job_module.verify_native_runtime(base/'codex.exe', prepared)
        except ValueError:
            pass
        else:
            raise AssertionError('changed companion binary must fail before execution')
    assert parse_result(stream(), 'q001')['native_complete']
    assert parse_result(stream(label='expired-01'), 'q001')['answer'] is None
    for value in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":1e999}'):
        try:
            strict_json(value)
        except ValueError:
            pass
        else:
            raise AssertionError('strict JSON must reject')
    for event_type in ('item.started', 'item.completed'):
        result = parse_result(stream([dict(type=event_type, item=dict(type='command_execution', command='SYNTHETIC'))]), 'q001')
        assert not result['native_complete'], 'even an unfinished unauthorized tool must reject'
    for item in (None, [], 'malformed'):
        try:
            parse_result(stream([dict(type='item.completed', item=item)]), 'q001')
        except ValueError:
            pass
        else:
            raise AssertionError('malformed native item must raise a controlled ValueError')
    assert not parse_result(stream([dict(type='turn.failed', error=dict(message='synthetic quota reset at unknown'))]), 'q001')['native_complete']
    for usage in (dict(input_tokens=0, cached_input_tokens=0, output_tokens=0),
                  dict(input_tokens=100, cached_input_tokens=101, output_tokens=1),
                  dict(input_tokens=True, cached_input_tokens=0, output_tokens=1)):
        assert not parse_result(stream(usage=usage), 'q001')['native_complete']
    with tempfile.TemporaryDirectory(dir=ROOT/'runtime', prefix='quality-binding-') as name:
        base = Path(name)
        prompt = base/'prompt.json'
        prompt.write_text('{"synthetic":true}', encoding='utf-8')
        manifest = dict(input_files={'prompt.json': hashlib.sha256(prompt.read_bytes()).hexdigest()}, source_files={})
        path = base/'prepared-manifest.json'
        path.write_text(json.dumps(manifest), encoding='utf-8')
        trusted_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        verify_prepared(base, trusted_sha)
        prompt.write_text('{"forged_expected_answer":true}', encoding='utf-8')
        manifest['input_files']['prompt.json'] = hashlib.sha256(prompt.read_bytes()).hexdigest()
        path.write_text(json.dumps(manifest), encoding='utf-8')
        try:
            verify_prepared(base, trusted_sha)
        except ValueError:
            pass
        else:
            raise AssertionError('coordinated self-reported hashes must not replace external trust')
    print('model job event checks passed; synthetic only, no model calls')


if __name__ == '__main__':
    main()
