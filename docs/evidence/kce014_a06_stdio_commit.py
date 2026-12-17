"""KCE-014/A06：同进程协调锁与有界出口的真实 stdio 合成试验。"""
import asyncio
from contextlib import suppress
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import RLock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'tests')]

from mcp.server.stdio import stdio_server
from kce_core.adapters.harness_mcp import make_server
from kce_core.publication.io import publication_state_snapshot
from test_harness import HarnessTests


class CommitStream:
    def __init__(self, downstream, fixture, mode, control):
        self.downstream = downstream
        self.fixture = fixture
        self.mode = mode
        self.control = control
        self.lock = RLock()
        self.queue = asyncio.Queue(maxsize=1)
        self.credentials = {}
        self.used = False
        self.accepted = 0
        self.rejected = 0
        self.pause = asyncio.Event()
        self.pause.set()

    def stamp(self):
        return publication_state_snapshot(self.fixture.root / '.knowledge/publications.json')[1]

    def revoke(self):
        with self.lock:
            self.fixture.authority.revoke(self.fixture.identifier, expected_revision=1)
            status = self.fixture.authority.status(self.fixture.identifier)
            assert status['state'] == 'revoked' and not status['readable']
            self.control.with_suffix('.revoked').write_text('done', encoding='utf-8')

    async def pump(self):
        while True:
            await self.pause.wait()
            message = await self.queue.get()
            if message is not None:
                await self.downstream.send(message)

    async def send(self, message):
        response = message.message
        result = getattr(response, 'result', None)
        payload = result.get('structuredContent') if isinstance(result, dict) else None
        if not isinstance(payload, dict) or not payload.get('ok'):
            await self.downstream.send(message)
            return
        token = self.credentials.pop(payload['request_id'])
        if not self.used:
            self.used = True
            if self.mode == 'before':
                self.revoke()
            elif self.mode == 'full':
                self.pause.clear()
                self.queue.put_nowait(None)
        with self.lock:
            stale = token != self.stamp()
            full = self.queue.full()
            if not stale and not full:
                self.queue.put_nowait(message)
                self.accepted += 1
                if self.mode == 'after':
                    self.revoke()
                self.control.with_suffix('.admission').write_text(json.dumps(dict(accepted=self.accepted, rejected=self.rejected)), encoding='utf-8')
                return
            self.rejected += 1
        if self.mode == 'full':
            await asyncio.wait_for(asyncio.to_thread(self.revoke), timeout=5)
            self.control.with_suffix('.unblocked').write_text('done', encoding='utf-8')
            self.pause.set()
        rejected = dict(request_id=payload['request_id'], ok=False,
                        error=dict(code='CONFLICT' if stale else 'UNAVAILABLE', message='合成提交拒绝'),
                        untrusted_data=True)
        result = dict(result)
        result.update(structuredContent=rejected, content=[dict(type='text', text=json.dumps(rejected))], isError=True)
        response = response.model_copy(update=dict(result=result))
        self.control.with_suffix('.admission').write_text(json.dumps(dict(accepted=self.accepted, rejected=self.rejected)), encoding='utf-8')
        await self.queue.put(replace(message, message=response))

    async def aclose(self):
        await self.downstream.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()


async def serve(mode, kind, control):
    fixture = HarnessTests()
    await fixture.asyncSetUp()
    completed = False
    try:
        async def search(query):
            return dict(paths=[] if kind == 'empty' else ['wiki/seed.md'], has_more=False)
        fixture.backend.search = search
        server = make_server(fixture.gateway)
        control.write_text(fixture.identifier, encoding='utf-8')
        async with stdio_server() as (read, write):
            stream = CommitStream(write, fixture, mode, control)
            ordinary = server.call_tool
            async def call(name, arguments, context=None):
                with stream.lock:
                    token = stream.stamp()
                result = await ordinary(name, arguments, context)
                if not result.is_error:
                    stream.credentials[result.structured_content['request_id']] = token
                return result
            server.call_tool = call
            task = asyncio.create_task(stream.pump())
            try:
                lowlevel = server._lowlevel_server
                await lowlevel.run(read, stream, lowlevel.create_initialization_options())
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                assert not stream.credentials
                control.with_suffix('.counts').write_text(json.dumps(dict(accepted=stream.accepted, rejected=stream.rejected)), encoding='utf-8')
        completed = True
    finally:
        fixture.temp.cleanup()
        assert not fixture.root.exists()
    assert completed and not stream.credentials
    control.with_suffix('.completed').write_text('cleaned', encoding='utf-8')


async def trial(mode, kind, control):
    process = await asyncio.create_subprocess_exec(sys.executable, '-X', 'utf8', str(Path(__file__).resolve()),
        '--serve', mode, kind, str(control), cwd=str(ROOT), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    stderr = asyncio.create_task(process.stderr.read())
    request_id = 0
    async def request(method, params):
        nonlocal request_id
        request_id += 1
        message = dict(jsonrpc='2.0', id=request_id, method=method, params=params)
        process.stdin.write((json.dumps(message) + '\n').encode('utf-8'))
        await process.stdin.drain()
        async with asyncio.timeout(90):
            while True:
                raw = await process.stdout.readline()
                assert raw, '服务端提前关闭'
                response = json.loads(raw)
                if response.get('id') == request_id:
                    assert 'error' not in response, response
                    return response['result']
    def payload_of(result):
        payload = result['structuredContent']
        assert payload == json.loads(result['content'][0]['text'])
        assert result.get('isError', False) == (not payload['ok'])
        return payload
    try:
        await request('initialize', dict(protocolVersion='2025-11-25', capabilities={},
            clientInfo=dict(name='kce-isolated-probe', version='1')))
        process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        await process.stdin.drain()
        result = await request('tools/call', dict(name='kb_search', arguments=dict(query='合成结论')))
        payload = payload_of(result)
        assert control.with_suffix('.revoked').read_text(encoding='utf-8') == 'done'
        admission = json.loads(control.with_suffix('.admission').read_text(encoding='utf-8'))
        assert admission == (dict(accepted=1, rejected=0) if mode == 'after' else dict(accepted=0, rejected=1))
        if mode == 'after':
            assert payload['ok']
            assert [hit['id'] for hit in payload['data']['hits']] == ([] if kind == 'empty' else [control.read_text(encoding='utf-8')])
        else:
            assert not payload['ok'] and 'data' not in payload
            assert payload['error']['code'] == ('CONFLICT' if mode == 'before' else 'UNAVAILABLE')
        followup = await request('tools/call', dict(name='kb_read', arguments=dict(id=control.read_text(encoding='utf-8'))))
        rejected = payload_of(followup)
        assert rejected['error']['code'] == 'FORBIDDEN' and 'data' not in rejected
        if mode == 'full':
            assert control.with_suffix('.unblocked').read_text(encoding='utf-8') == 'done'
        process.stdin.close()
        code = await asyncio.wait_for(process.wait(), timeout=60)
        errors = await asyncio.wait_for(stderr, timeout=10)
        assert code == 0, errors.decode('utf-8', errors='replace')[-2000:]
    finally:
        if process.returncode is None:
            process.kill()
            await asyncio.wait_for(process.wait(), timeout=10)
        if not stderr.done():
            stderr.cancel()
            with suppress(asyncio.CancelledError):
                await stderr
    assert control.with_suffix('.completed').read_text(encoding='utf-8') == 'cleaned'
    assert json.loads(control.with_suffix('.counts').read_text(encoding='utf-8')) == admission
    return dict(mode=mode, kind=kind, ok=payload['ok'], has_data='data' in payload)


async def main():
    rows = []
    for mode in ('before', 'after', 'full'):
        for kind in ('hit', 'empty'):
            with TemporaryDirectory(dir=ROOT / 'runtime') as folder:
                rows.append(await trial(mode, kind, Path(folder) / 'control'))
    print(json.dumps(dict(result='pass', trials=rows,
        scope='真实MCP 2.3.0 stdio；真实批准撤权与Gateway；同进程RLock、固定一槽试验队列及人工暂停泵。未认证跨进程锁、真实管道缓冲饱和或正式部署。'), ensure_ascii=False))


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == '--serve':
        asyncio.run(serve(sys.argv[2], sys.argv[3], Path(sys.argv[4])))
    else:
        asyncio.run(main())
