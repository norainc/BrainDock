import argparse
import asyncio
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
from threading import get_ident
from time import monotonic

CONTROL = Path('/control/current.json')
CODE = Path('/tmp/a06-live-code')


def emit(value):
    print(json.dumps(value), flush=True)


def marker():
    return json.loads(CONTROL.read_bytes())


def writer(action):
    assert os.geteuid() == 10003
    current = marker() if CONTROL.exists() else {'epoch': 0}
    value = dict(epoch=current['epoch'] + 1, active=action != 'revoke')
    temporary = CONTROL.with_name('next.json')
    with temporary.open('xb') as stream:
        stream.write(json.dumps(value, sort_keys=True).encode())
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o644)
    temporary.replace(CONTROL)


async def reader():
    assert os.geteuid() == 10002 and not os.getgroups()
    sys.path.insert(0, str(CODE / 'packages'))
    from kce_core import validation
    from kce_core.errors import KCEError
    from kce_core.harness import load_gateway
    from kce_core.publication.authority import _freeze_input
    from kce_core.publication.io import checked, publication_state_bytes
    data = Path('/data')
    vault = data / 'vault'
    checks = {}
    for root in (vault, data / 'capabilities'):
        assert os.statvfs(root).f_flag & os.ST_RDONLY
    try:
        CONTROL.write_bytes(b'forged')
    except PermissionError:
        checks['reader_cannot_write_publication_pointer'] = True
    else:
        raise AssertionError('reader can modify marker')
    shutil.copytree('/seed/runtime', data / 'runtime', dirs_exist_ok=True)
    frozen = json.loads((data / 'frozen.json').read_bytes())
    assert len(frozen['dataset']) == 1000
    assert all(sha256((data / name).read_bytes()).hexdigest() == digest for name, digest in frozen['dataset'].items())
    gateway = load_gateway(data / 'deployment.yaml')
    authority = gateway.router.adapter.grant_lookup.__self__
    with authority.read_scope() as finish:
        state = authority._lookup_state()
        finish()
    snapshot = _freeze_input({'records': state['records']})
    _, policy = authority._policy(_snapshot=True)
    digest = sha256(publication_state_bytes(checked(vault, '.knowledge/publications.json'))).hexdigest()
    schema = validation.publication_schema_digest()
    cli = gateway.router.adapter.backend
    _, env, _ = cli._command()
    os.environ.update({key: value for key, value in env.items() if key.startswith(('BASIC_MEMORY_', 'HF_', 'TRANSFORMERS_'))})
    os.environ.update(BASIC_MEMORY_FORCE_LOCAL='true', BASIC_MEMORY_EXPLICIT_ROUTING='true', BASIC_MEMORY_INDEX_CHANGES='false')
    from basic_memory.mcp.async_client import get_client
    from basic_memory.mcp.clients.project import ProjectClient
    from basic_memory.mcp.clients.search import SearchClient
    from basic_memory.schemas.search import SearchQuery
    tasks = {task['label']: task for task in json.loads((data / 'tasks.json').read_bytes())['tasks']}
    ticket = None
    proved_http = None
    proof_count = 0

    def command(action):
        emit({'command': action})
        assert json.loads(sys.stdin.readline()) == {'done': action}

    def verify():
        if (ticket is None or proved_http is not http or http.is_closed
                or not marker()['active'] or marker() != ticket):
            raise KCEError('CONFLICT', '代际证明失效')

    @contextmanager
    def scope():
        verify()
        selected = ticket.copy()
        context = dict(authority=authority, domain=authority.domain_id, thread=get_ident(), task=asyncio.current_task(),
                       active=True, signature=(str(vault), policy, digest), lookup_snapshot=snapshot, lookup_schema_sha=schema)
        token = authority._read_context.set(context)
        def finish():
            verify()
            if selected != ticket:
                raise KCEError('CONFLICT', '代际已切换')
            authority._lookup_state()
        try:
            finish()
            yield finish
            finish()
        finally:
            context['active'] = False
            authority._read_context.reset(token)

    gateway._read_scope = scope
    async with cli.connect() as backend, get_client(project_name='main') as http:
        gateway.router.adapter.backend = backend
        await backend.ready()
        gateway.prepare_observatory()
        projects = ProjectClient(http)
        listing = await projects.list_projects()
        main = next(project for project in listing.projects if project.name == 'main')
        search = SearchClient(http, main.external_id)
        async def revalidate():
            nonlocal ticket, proof_count, proved_http
            proof = await ProjectClient(http).get_status(main.external_id)
            expected = {Path(path).relative_to('vault').as_posix(): checksum for path, checksum in frozen['dataset'].items()}
            assert {file.path: file.checksum for file in proof.observed_files} == expected
            assert proof.total_files == proof.readiness.indexed_entities == 1000
            assert str(proof.readiness.phase) == 'idle'
            assert all(stage.pending == 0 for stage in proof.readiness.stages)
            ticket = marker()
            assert ticket['active']
            proved_http = http
            proof_count += 1
        action = None
        async def fast_search(query):
            verify()
            response = await search.search(SearchQuery(text=query, entity_types=['entity']).model_dump(mode='json'), page=1, page_size=30)
            if action == 'close_index_client':
                await http.aclose()
            elif action:
                command(action)
            return dict(paths=list(dict.fromkeys(item.file_path for item in response.results)), has_more=response.has_more)
        backend.search = fast_search
        async def query(label):
            task = tasks[label]
            return await gateway.call('kb_search', dict(query=task['query'], top_k=5, budget_bytes=1500))
        async def refusal(label, name):
            response = await query(label)
            checks[name] = response['ok'] is False and response['error']['code'] == 'CONFLICT' and 'data' not in response
            assert checks[name], response
        await refusal('no-answer-01', 'unverified_index_refused')
        await revalidate()
        for label in ('hot-01', 'no-answer-01'):
            response = await query(label)
            checks['healthy_' + label] = response['ok'] and [hit['id'] for hit in response['data']['hits']] == tasks[label]['expected']
            assert checks['healthy_' + label], response
        action = 'switch'
        await refusal('hot-01', 'inflight_real_hit_generation_switch_refused')
        action = None
        await revalidate()
        checks['switch_revalidation_recovers'] = (await query('hot-01'))['ok']
        action = 'revoke'
        await refusal('hot-01', 'inflight_real_hit_control_revocation_refused')
        action = None
        await refusal('no-answer-01', 'revoked_generation_empty_result_refused')
        command('switch')
        await revalidate()
        checks['new_generation_empty_recovers'] = (await query('no-answer-01'))['ok']
        action = 'close_index_client'
        await refusal('no-answer-01', 'real_search_client_close_inflight_refused')
        checks['official_http_client_actually_closed'] = http.is_closed
        action = None
        await refusal('hot-01', 'closed_index_client_old_proof_refused')
        previous_http = http
        async with get_client(project_name='main') as reconnected_http:
            http = reconnected_http
            search = SearchClient(http, main.external_id)
            checks['reconnected_http_is_new_open_instance'] = http is not previous_http and not http.is_closed
            assert checks['reconnected_http_is_new_open_instance']
            await refusal('hot-01', 'new_client_old_proof_hit_refused')
            await refusal('no-answer-01', 'new_client_old_proof_empty_refused')
            before_reconnect = proof_count
            await revalidate()
            checks['reconnect_requires_new_official_proof'] = proof_count == before_reconnect + 1 and proved_http is http
            for label in ('hot-01', 'no-answer-01'):
                response = await query(label)
                checks['reconnected_verified_' + label] = response['ok'] and [
                    hit['id'] for hit in response['data']['hits']
                ] == tasks[label]['expected']
                assert checks['reconnected_verified_' + label], response
    assert all(checks.values())
    emit(dict(result='pass', checks=checks, official_index_proofs=proof_count,
              scope='真实1000篇冻结只读卷、BM公开ASGI及MCP与Gateway；写UID10003/读UID10002；控制撤销为外加实验门禁，原批准源未改。关闭及重连真实HTTP客户端，证明绑定该对象与is_closed；未重启BM服务、破坏BM存储或认证正式发送线性化。无性能结论。'))


def coordinate():
    assert os.geteuid() == 0
    shutil.copytree('/src/packages/kce_core', CODE / 'packages/kce_core', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree('/src/specs', CODE / 'specs')
    os.chown('/control', 10003, 10003)
    def publish(action):
        subprocess.run([sys.executable, __file__, '--writer', action], user=10003, group=10003, extra_groups=[],check=True, timeout=15)
    publish('switch')
    with open('/tmp/reader-errors.log', 'w') as errors:
        with subprocess.Popen([sys.executable, __file__, '--reader'], user=10002, group=10002, extra_groups=[],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, encoding='utf-8') as process:
            selector = selectors.DefaultSelector()
            selector.register(process.stdout, selectors.EVENT_READ)
            deadline = monotonic() + 270
            result = None
            try:
                while monotonic() < deadline:
                    if not selector.select(timeout=min(2, max(0, deadline - monotonic()))):
                        continue
                    line = process.stdout.readline()
                    if not line:
                        break
                    value = json.loads(line)
                    if 'command' in value:
                        action = value['command']
                        assert action in ('switch', 'revoke')
                        publish(action)
                        process.stdin.write(json.dumps({'done': action}) + '\n')
                        process.stdin.flush()
                    else:
                        result = value
                if result is None:
                    raise RuntimeError('reader did not finish: ' + Path('/tmp/reader-errors.log').read_text()[-1600:])
                assert process.wait(timeout=10) == 0
                emit(result)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                selector.close()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--writer']:
        writer(sys.argv[2])
    elif sys.argv[1:] == ['--reader']:
        asyncio.run(reader())
    else:
        coordinate()
