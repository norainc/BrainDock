"""验证 Windows 上正式 MCP 启动器与真实 Basic Memory 的工具合同。"""

import asyncio
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'runtime/kce014'
SOURCE = RUNTIME / 'authority-full-eval-20261212T192634'
LAUNCHER = ROOT / 'scripts/kce-mcp.py'
sys.path.insert(0, str(ROOT / 'packages'))

from mcp import Client, StdioServerParameters
from kce_core.harness import TOOL_SCHEMAS


def approved_files(directory, frozen):
    return all(sha256((directory / name).read_bytes()).hexdigest() == digest
               for name, digest in frozen['dataset'].items())


def payload(result):
    data = result.structured_content
    assert data == json.loads(result.content[0].text)
    assert result.is_error == (not data['ok'])
    return data


async def probe(base):
    frozen = json.loads((SOURCE / 'frozen.json').read_bytes())
    assert len(frozen['dataset']) == 1000 and approved_files(SOURCE, frozen)
    authority_files = ('deployment.yaml', 'deployment.harness.json',
                       'vault/.knowledge/review-policy.json', 'vault/.knowledge/publications.json')
    authority_hashes = {name: sha256((SOURCE / name).read_bytes()).hexdigest() for name in authority_files}
    for name in ('vault', 'capabilities', 'runtime'):
        shutil.copytree(SOURCE / name, base / name)
    for name in ('deployment.yaml', 'deployment.harness.json'):
        shutil.copy2(SOURCE / name, base / name)
    profile = base / 'runtime/bm/profile-v1/config.json'
    config = json.loads(profile.read_bytes())
    assert config['default_project'] == 'main' and set(config['projects']) == {'main'}
    assert config['projects']['main']['mode'] == 'local'
    config['projects']['main']['path'] = str(base / 'vault')
    config['index_changes'] = False
    config['ensure_frontmatter_on_sync'] = False
    profile.write_text(json.dumps(config), encoding='utf-8')

    raw_tasks = (SOURCE / 'tasks.json').read_bytes()
    assert sha256(raw_tasks).hexdigest() == frozen['tasks_sha256']
    tasks = {row['label']: row for row in json.loads(raw_tasks)['tasks']}
    params = StdioServerParameters(command=sys.executable,
        args=['-I', str(LAUNCHER), '--config', str(base / 'deployment.yaml')], cwd=str(ROOT))
    checks = []
    async with Client(params, mode='legacy', read_timeout_seconds=180, cache=None) as client:
        response = await client.list_tools()
        tools = {tool.name: tool for tool in response.tools}
        assert set(tools) == TOOL_SCHEMAS.keys()
        assert all(tool.input_schema == TOOL_SCHEMAS[name] for name, tool in tools.items())
        assert tools['kb_search'].annotations.read_only_hint
        assert not tools['kb_capture'].annotations.read_only_hint
        checks.append('tool_schema_and_annotations')

        hot_ids = []
        for name in ('hot-01', 'no-answer-01'):
            task = tasks[name]
            row = payload(await client.call_tool('kb_search', dict(query=task['query'], top_k=5, budget_bytes=1500)))
            assert row['ok'], row
            ids = [hit['id'] for hit in row['data']['hits']]
            assert ids == task['expected'], dict(name=name, count=len(ids))
            if name == 'hot-01':
                hot_ids = ids
            checks.append(name)
        read = payload(await client.call_tool('kb_read', dict(id=hot_ids[0], section='quick')))
        assert read['ok'] and read['data']['id'] == hot_ids[0]
        checks.append('approved_quick_read')

        for name, arguments, code in (
            ('kb_read', dict(id=hot_ids[0], reviewer=True), 'INVALID_ARGUMENT'),
            ('publish', {}, 'UNSUPPORTED'),
        ):
            row = payload(await client.call_tool(name, arguments))
            assert row['ok'] is False and row['error']['code'] == code and 'data' not in row, row
            checks.append(code)

    assert approved_files(SOURCE, frozen) and approved_files(base, frozen)
    assert all(sha256((directory / name).read_bytes()).hexdigest() == digest
               for directory in (SOURCE, base) for name, digest in authority_hashes.items())
    checks.append('frozen_source_unchanged')
    startup = subprocess.run([sys.executable, '-I', str(LAUNCHER), '--config', str(base / 'missing.yaml')],
                             capture_output=True, text=True, timeout=90)
    assert startup.returncode == 5 and not startup.stdout.strip()
    assert startup.stderr.strip() == 'KCE gateway unavailable; inspect trusted deployment locally'
    checks.append('failed_start_isolated')
    return checks


if __name__ == '__main__':
    assert sys.version_info[:2] == (3, 12)
    assert version('mcp') == '2.3.0' and version('basic-memory') == '1.0.0'
    with TemporaryDirectory(dir=RUNTIME, prefix='a06-public-launcher-') as directory:
        results = asyncio.run(probe(Path(directory)))
    print(json.dumps(dict(result='pass', checks=results, fixture_notes=1000, mcp=version('mcp'),
                          basic_memory=version('basic-memory'), python=sys.version.split()[0])))
