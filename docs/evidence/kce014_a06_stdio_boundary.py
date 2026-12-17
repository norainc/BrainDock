"""合成夹具，测量 Gateway 最终检查与 MCP stdio 发送的边界。"""

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'tests')]

from mcp import Client, StdioServerParameters
from kce_core.adapters.harness_mcp import make_server
from test_harness import HarnessTests


async def serve(mode, fixture_record):
    fixture = HarnessTests()
    await fixture.asyncSetUp()
    try:
        server = make_server(fixture.gateway)
        assert fixture.authority.status(fixture.identifier)['readable']
        fixture_record.write_text(fixture.identifier, encoding='utf-8')

        def revoke():
            fixture.authority.revoke(fixture.identifier, expected_revision=1)
            state = fixture.authority.status(fixture.identifier)
            assert state['state'] == 'revoked' and not state['readable']
            fixture_record.with_suffix('.revoked').write_text(fixture.identifier, encoding='utf-8')

        if mode == 'in_gateway':
            read = fixture.backend.read

            async def read_then_revoke(relative):
                result = await read(relative)
                revoke()
                return result

            fixture.backend.read = read_then_revoke
        elif mode == 'before_sdk_send':
            call = server.call_tool

            async def call_then_revoke(name, arguments, context=None):
                result = await call(name, arguments, context)
                if not result.is_error:
                    revoke()
                return result

            server.call_tool = call_then_revoke
        await server.run_stdio_async()
    finally:
        fixture.doCleanups()


async def probe():
    observations = {}
    for mode in ('in_gateway', 'before_sdk_send'):
        with TemporaryDirectory(dir=ROOT / 'runtime') as folder:
            fixture_record = Path(folder) / 'fixture.id'
            observations[mode] = await observe(mode, fixture_record)
    print(json.dumps(observations, indent=2))


async def observe(mode, fixture_record):
    params = StdioServerParameters(command=sys.executable,
        args=['-X', 'utf8', str(Path(__file__).resolve()), '--serve', mode, str(fixture_record)], cwd=str(ROOT))
    async with Client(params, mode='legacy', read_timeout_seconds=60, cache=None) as client:
        identifier = fixture_record.read_text(encoding='utf-8')
        args = {'id': identifier}
        result = await client.call_tool('kb_read', args)
        payload = result.structured_content
        assert isinstance(payload, dict), result
        assert payload == json.loads(result.content[0].text)
        assert result.is_error == (not payload['ok'])
        assert fixture_record.with_suffix('.revoked').read_text(encoding='utf-8') == identifier
        if mode == 'in_gateway':
            assert not payload['ok'] and payload['error']['code'] == 'FORBIDDEN' and 'data' not in payload, payload
        else:
            assert payload['ok'] and payload['data']['id'] == identifier, payload
            followup = await client.call_tool('kb_read', args)
            rejected = followup.structured_content
            assert followup.is_error and rejected['error']['code'] == 'FORBIDDEN' and 'data' not in rejected, followup
        return dict(ok=payload['ok'], has_data='data' in payload,
                    error=payload.get('error', {}).get('code'))


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--serve' and sys.argv[2] in {'in_gateway', 'before_sdk_send'}:
        asyncio.run(serve(sys.argv[2], Path(sys.argv[3])))
    else:
        asyncio.run(probe())
