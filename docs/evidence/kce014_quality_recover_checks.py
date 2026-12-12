"""纯合成检查quota恢复前置条件；不运行CLI/模型或修改评测包。"""
from copy import deepcopy
from datetime import datetime, timezone
import io
from pathlib import Path
import subprocess
import tempfile
from kce014_quality_recover import ROOT, quota_without_answer, verify_quota_receipt, run_native


def main():
    message = 'You have hit your usage limit; try again at 4:55 PM.'
    events = [dict(type='thread.started'), dict(type='turn.started'),
              dict(type='error', message=message), dict(type='turn.failed', error=dict(message=message))]
    record = dict(exit_code=1, input_unchanged=True, parsed=dict(answer=None, usage=[], errors=events[2:],
        native_complete=False, unexpected_tools=[], events=[
            dict(type='thread.started'), dict(type='turn.started'),
            dict(type='error', message=message), dict(type='turn.failed', error=dict(message=message))]))
    assert quota_without_answer(record)
    for change in ('answer', 'usage', 'tools', 'item', 'other_error', 'success', 'changed'):
        broken = deepcopy(record)
        if change == 'answer': broken['parsed']['answer'] = dict(abstain=True)
        if change == 'usage': broken['parsed']['usage'] = [dict(input_tokens=100)]
        if change == 'tools': broken['parsed']['unexpected_tools'] = [dict(type='tool_call')]
        if change == 'item': broken['parsed']['events'].insert(1, dict(type='item.started'))
        if change == 'other_error': broken['parsed']['events'][2]['message'] = 'network failure'
        if change == 'success': broken['exit_code'] = 0
        if change == 'changed': broken['input_unchanged'] = False
        assert not quota_without_answer(broken), change
    digest = 'a' * 64
    receipt = dict(source_sha256=digest, reset_at_interpreted='2026-12-06T16:55:00+08:00',
                   original_observed_at='2026-12-06T04:57:30+00:00')
    now = datetime(2026, 12, 6, 10, tzinfo=timezone.utc)
    verify_quota_receipt(receipt, digest, now)
    for change in ('sha', 'future', 'naive', 'before_observation'):
        broken = dict(receipt)
        if change == 'sha': broken['source_sha256'] = 'b' * 64
        if change == 'future': broken['reset_at_interpreted'] = '2026-12-07T16:55:00+08:00'
        if change == 'naive': broken['reset_at_interpreted'] = '2026-12-06T16:55:00'
        if change == 'before_observation': broken['reset_at_interpreted'] = '2026-12-05T16:55:00+08:00'
        try:
            verify_quota_receipt(broken, digest, now)
        except ValueError:
            pass
        else:
            raise AssertionError(change)
    class FakeProcess:
        pid = 99999999
        def __init__(self, mode):
            self.mode, self.returncode, self.calls, self.killed = mode, None, 0, False
            self.stdin, self.stdout, self.stderr = io.StringIO(), io.StringIO(), io.StringIO()
        def poll(self): return self.returncode
        def kill(self): self.killed, self.returncode = True, -9
        def wait(self, timeout): return self.returncode
        def communicate(self, *args, **kwargs):
            self.calls += 1
            if self.mode == 'unicode': raise UnicodeError('synthetic')
            if self.mode == 'timeout':
                raise subprocess.TimeoutExpired('synthetic', kwargs['timeout'], output=b'partial', stderr=b'partial-error')
            self.returncode = 0
            return 'synthetic stdout', ''
    class MustNotClose:
        def close(self): raise AssertionError('would block on Windows reader lock')
    with tempfile.TemporaryDirectory(dir=ROOT / 'runtime/kce014', prefix='quota-recovery-check-') as temp:
        base = Path(temp)
        for mode in ('ok', 'unicode', 'timeout', 'started_write_failure'):
            process = FakeProcess(mode)
            if mode == 'timeout':
                process.stdin, process.stdout, process.stderr = MustNotClose(), MustNotClose(), MustNotClose()
            path = base / (mode + '.json')
            if mode == 'started_write_failure': path.write_text('existing', encoding='utf-8')
            pid, code, stdout, stderr, lifecycle = run_native(['synthetic'], 'synthetic', {}, path,
                                                            factory=lambda *args, **kwargs: process)
            assert pid == process.pid and lifecycle['root_exit_confirmed']
            assert not lifecycle['process_tree_cleanup_certified']
            if mode == 'ok': assert code == 0 and not lifecycle['errors']
            else: assert code != 0 and process.killed and lifecycle['errors']
            if mode == 'timeout':
                assert stdout == 'partial' and 'partial-error' in stderr
                assert lifecycle['pipes_left_open_due_to_failure']
                assert not any('pipe_close_' in error for error in lifecycle['errors'])
    print('quota-only recovery guards passed; answer/usage/tool/changed-input/future reset rejected; no model calls')


if __name__ == '__main__':
    main()
