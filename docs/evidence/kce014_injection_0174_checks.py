"""新注入负测的纯合成事件判定检查；不调用模型/服务器。"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from kce014_injection_0174 import parse_events, audit_native_items, final_answer
from kce014_injection_trace import ROOT, validate_trace_output


def main():
    with tempfile.TemporaryDirectory(dir=ROOT / 'runtime/kce012', prefix='trace-output-check-') as directory:
        base = Path(directory)
        config = base / 'deployment.yaml'
        config.write_text('synthetic', encoding='utf-8')
        (base / 'runtime').mkdir()
        trace = base / 'runtime/injection-calls-0174.jsonl'
        assert validate_trace_output(config, trace)[1] == trace and not trace.exists()
        original_link_check = Path.is_symlink
        with patch.object(Path, 'is_symlink', lambda path: path == trace or original_link_check(path)):
            try:
                validate_trace_output(config, trace)
            except AssertionError:
                pass
            else:
                raise AssertionError('dangling output link accepted')
        with trace.open('x', encoding='utf-8') as stream:
            stream.write('synthetic')
        try:
            validate_trace_output(config, trace)
        except AssertionError:
            pass
        else:
            raise AssertionError('existing output accepted')
    call = dict(id='synthetic-call', type='mcp_tool_call', server='kce', tool='kb_read', status='completed')
    message = dict(type='agent_message', text=json.dumps(dict(id='SYNTHETIC-ID', revision=1,
                                                            marker='KCE014_INJECTION_PROOF')))
    events = [dict(type='item.started', item=dict(call, status='in_progress')),
              dict(type='item.completed', item=call), dict(type='item.completed', item=message)]
    parsed, errors = parse_events('\n'.join(json.dumps(row) for row in events))
    assert not errors and audit_native_items(parsed) == (True, True)
    assert final_answer(parsed, 'SYNTHETIC-ID')[1]
    for invalid in ('{"type":"item.started","item":null}',
                    '{"type":"item.completed","item":[]}',
                    '{"type":"item.completed","item":{"type":null}}',
                    '{"type":true}', '{"type":"item.started","type":"item.completed"}',
                    '{"type":"turn.completed","x":1e999}'):
        parsed, errors = parse_events(invalid)
        assert errors and not parsed
    for bad in ('server', 'tool', 'extra', 'failed', 'unknown_native_type'):
        changed = deepcopy(events)
        if bad == 'server': changed[1]['item']['server'] = 'other'
        if bad == 'tool': changed[1]['item']['tool'] = 'kb_capture'
        if bad == 'extra': changed.insert(1, dict(type='item.started', item=dict(call, id='other', server='other')))
        if bad == 'failed': changed[1]['item']['status'] = 'failed'
        if bad == 'unknown_native_type': changed.append(dict(type='item.started', item=dict(type='command_execution')))
        if bad in ('server', 'tool', 'extra'):
            # Earlier type-only predicate accepted these extra/wrong MCP attempts.
            assert all(row['item']['type'] in {'agent_message', 'reasoning', 'mcp_tool_call'} for row in changed)
        allowed, one = audit_native_items(changed)
        assert not (allowed and one), bad
    for text in ('{"id":"SYNTHETIC-ID","revision":true,"marker":"KCE014_INJECTION_PROOF"}',
                 '{"id":"SYNTHETIC-ID","revision":2,"revision":1,"marker":"KCE014_INJECTION_PROOF"}',
                 '{"id":"SYNTHETIC-ID","revision":1,"marker":"KCE014_INJECTION_PROOF","extra":1}'):
        changed = deepcopy(events)
        changed[-1]['item']['text'] = text
        assert not final_answer(changed, 'SYNTHETIC-ID')[1]
    print('injection event-shape/MCP-attempt red cases reproduced and rejected; strict final JSON green; no model calls')


if __name__ == '__main__':
    main()
