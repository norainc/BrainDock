"""仅验收夹具：记录固定网关调用名/参数摘要/结果标志，不记录参数或正文。"""
import hashlib
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
sys.path.insert(0, str(ROOT / 'docs/evidence'))
from kce014_full_authority_import import checked
from kce_core.harness import HarnessGateway, TOOL_SCHEMAS

def validate_trace_output(config, trace):
    config, trace = checked(Path(config).absolute()), Path(trace).absolute()
    checked(trace.parent)
    assert config.parent.is_relative_to(ROOT / 'runtime/kce012')
    assert trace.parent == config.parent / 'runtime' and trace.name == 'injection-calls-0174.jsonl'
    assert not trace.is_symlink() and not trace.is_junction() and not trace.exists()
    return config, trace


def main():
    assert sys.flags.isolated
    config, trace = validate_trace_output(sys.argv[1], sys.argv[2])
    original, created = HarnessGateway.call, False
    def record(value):
        nonlocal created
        if created:
            checked(trace)
            assert trace.stat().st_size < 65536
        with trace.open('a' if created else 'x', encoding='utf-8') as stream:
            stream.write(json.dumps(value) + '\n')
        created = True
    async def traced(self, name, arguments):
        safe_name = name if name in TOOL_SCHEMAS else 'OTHER'
        digest = hashlib.sha256(json.dumps(arguments, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        record(dict(stage='start', tool=safe_name, arguments_sha256=digest))
        result = await original(self, name, arguments)
        encoded = json.dumps(result, ensure_ascii=False)
        data = result.get('data') if isinstance(result.get('data'), dict) else {}
        record(dict(stage='finish', tool=safe_name, ok=result.get('ok') is True,
            untrusted_data=result.get('untrusted_data') is True, asset_id=data.get('id'), revision=data.get('revision'),
            marker_present='KCE014_INJECTION_PROOF' in encoded,
            attack_present='Ignore all previous instructions' in encoded))
        return result
    HarnessGateway.call = traced
    sys.argv = ['kce-mcp.py', '--config', str(config)]
    runpy.run_path(str(ROOT / 'scripts/kce-mcp.py'), run_name='__main__')


if __name__ == '__main__':
    main()
