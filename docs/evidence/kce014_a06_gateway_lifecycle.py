"""KCE-014 A06：冻结 Linux 夹具的真实 BM/Gateway 生命周期联测。"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic

CODE = Path('/tmp/a06-lifecycle-code')
DATA = Path('/data')


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def configure():
    sys.path.insert(0, str(CODE / 'packages'))
    from kce_core.harness import load_gateway
    from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
    class ManualIndexCLI(BasicMemoryCLI):
        def _command(self):
            command, environment, directory = super()._command()
            environment.update(BASIC_MEMORY_INDEX_CHANGES='false', BASIC_MEMORY_FORCE_LOCAL='true', BASIC_MEMORY_EXPLICIT_ROUTING='true')
            return command, environment, directory
    gateway = load_gateway(DATA / 'deployment.yaml')
    original = gateway.router.adapter.backend
    cli = ManualIndexCLI(original.vault, original.runtime, index_timeout_seconds=900)
    return gateway, cli


async def observe():
    gateway, cli = configure()
    tasks = {item['label']: item for item in json.loads((DATA / 'tasks.json').read_bytes())['tasks']}
    outcomes = {}
    startup_failure = None
    failure_stage = 'connect'
    try:
        async with cli.connect() as backend:
            gateway.router.adapter.backend = backend
            failure_stage = 'ready'
            await backend.ready()
            gateway.prepare_observatory()
            failure_stage = 'query'
            for label in ('hot-01', 'no-answer-01'):
                outcomes[label] = await gateway.call('kb_search', dict(query=tasks[label]['query'], top_k=5, budget_bytes=1500))
            failure_stage = 'disconnect'
        for label in ('hot-01', 'no-answer-01'):
            outcomes['closed_' + label] = await gateway.call('kb_search', dict(query=tasks[label]['query'], top_k=5, budget_bytes=1500))
    except Exception as error:
        from kce_core.errors import KCEError
        if not isinstance(error, KCEError):
            raise
        startup_failure = error.code
    emit(dict(pid=os.getpid(), outcomes=outcomes, startup_failure=startup_failure,
              failure_stage=failure_stage if startup_failure else None))


def run():
    assert os.geteuid() == 10002
    shutil.copytree('/seed/runtime', DATA / 'runtime', dirs_exist_ok=True)
    frozen = json.loads((DATA / 'frozen.json').read_bytes())
    assert len(frozen['dataset']) == 1000
    assert all(sha256((DATA / name).read_bytes()).hexdigest() == digest for name, digest in frozen['dataset'].items())
    assert os.statvfs(DATA / 'vault').f_flag & os.ST_RDONLY
    tasks = {item['label']: item for item in json.loads((DATA / 'tasks.json').read_bytes())['tasks']}
    _, cli = configure()
    profile = cli.runtime / 'profile-v1'
    phases, checks = [], {}

    def record(label):
        started = monotonic()
        result = subprocess.run([sys.executable, __file__, '--observe'], capture_output=True, text=True, encoding='utf-8', timeout=180)
        row = dict(phase=label, exit_code=result.returncode, elapsed_ms=(monotonic() - started) * 1000)
        if result.returncode:
            row['diagnostic_tail'] = result.stderr[-1800:]
        else:
            row.update(json.loads(result.stdout.strip().splitlines()[-1]))
        phases.append(row)
        assert result.returncode == 0, row
        return row

    def preserve(label):
        archive = DATA / 'runtime' / label
        archive.mkdir(exist_ok=False)
        for name in ('memory.db', 'memory.db-wal', 'memory.db-shm'):
            source = profile / name
            if source.exists():
                assert source.resolve().is_relative_to((DATA / 'runtime').resolve())
                source.rename(archive / name)
        assert (archive / 'memory.db').is_file()
        return archive

    def refused(value):
        return value.get('ok') is False and value.get('error', {}).get('code') == 'UNAVAILABLE' and 'data' not in value

    def healthy(row):
        if row['startup_failure'] is not None:
            return False
        outputs = row['outcomes']
        for label in ('hot-01', 'no-answer-01'):
            if not outputs.get(label, {}).get('ok'):
                return False
            if [hit['id'] for hit in outputs[label]['data']['hits']] != tasks[label]['expected']:
                return False
            if not refused(outputs.get('closed_' + label, {})):
                return False
        return True

    def negative(row):
        if row['startup_failure'] is not None:
            return row['startup_failure'] == 'UNAVAILABLE' and row['failure_stage'] in ('connect', 'ready') and not row['outcomes']
        return all(refused(row['outcomes'].get(label, {})) for label in ('hot-01', 'no-answer-01'))

    completed = False
    try:
        checks['healthy_gateway_and_closed_session'] = healthy(record('healthy'))
        assert checks['healthy_gateway_and_closed_session']
        checks['restart_gateway_and_closed_session'] = healthy(record('healthy-restart'))
        assert checks['restart_gateway_and_closed_session']
        preserved = preserve('healthy-preserved')
        preserved_sha = sha256((preserved / 'memory.db').read_bytes()).hexdigest()
        checks['missing_queries_or_startup_refused'] = negative(record('database-missing'))
        preserve('missing-recreated-preserved')
        with (profile / 'memory.db').open('xb') as stream:
            stream.write(b'Synthetic invalid SQLite header for A06 lifecycle probe\n')
        corrupt_sha = sha256((profile / 'memory.db').read_bytes()).hexdigest()
        checks['corrupt_queries_or_startup_refused'] = negative(record('database-corrupt'))
        damaged = preserve('corrupt-preserved')
        checks['corrupt_bytes_preserved'] = sha256((damaged / 'memory.db').read_bytes()).hexdigest() == corrupt_sha
        command, environment, directory = cli._command()
        index_started = monotonic()
        try:
            rebuilt = subprocess.run([*command, 'project', 'index', 'main'], env=environment, cwd=directory,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8', timeout=900)
        except subprocess.TimeoutExpired as error:
            emit(dict(index_result='timeout', elapsed_ms=(monotonic() - index_started) * 1000,
                      stderr_tail=(error.stderr or b'')[-1800:].decode('utf-8', errors='replace')))
            raise
        emit(dict(index_result='completed', exit_code=rebuilt.returncode,
                  elapsed_ms=(monotonic() - index_started) * 1000,
                  stderr_tail=rebuilt.stderr[-1800:] if rebuilt.returncode else ''))
        assert rebuilt.returncode == 0
        checks['official_rebuild_gateway_recovers'] = healthy(record('rebuilt'))
        checks['rebuilt_restart_gateway_recovers'] = healthy(record('rebuilt-restart'))
        checks['healthy_database_preserved'] = sha256((preserved / 'memory.db').read_bytes()).hexdigest() == preserved_sha
        checks['frozen_markdown_unchanged'] = all(sha256((DATA / name).read_bytes()).hexdigest() == digest for name, digest in frozen['dataset'].items())
        checks['distinct_observer_processes'] = len({row['pid'] for row in phases}) == len(phases)
        completed = len(checks) == 10 and all(checks.values()) and len(phases) == 6 and all(row['exit_code'] == 0 for row in phases)
    finally:
        emit(dict(result='pass' if completed else 'incomplete', checks=checks, phases=phases,
            scope='冻结1000篇只读源，实际BM独立stdio服务生命周期，实际load_gateway；手工接入ManualIndexCLI并执行backend.ready；沿既有完整校验，无代际快路，无性能或对外发送结论。启动失败保留空outcomes，不计Gateway响应。'))
    assert completed


if __name__ == '__main__':
    if sys.argv[1:] == ['--observe']:
        asyncio.run(observe())
    elif sys.argv[1:] == ['--run']:
        run()
    else:
        assert os.geteuid() == 0
        shutil.copytree('/src/packages/kce_core', CODE / 'packages/kce_core', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree('/src/specs', CODE / 'specs')
        os.chmod(CODE, 0o755)
        result = subprocess.run([sys.executable, __file__, '--run'], user=10002, group=10002, extra_groups=[], timeout=1500)
        sys.exit(result.returncode)
