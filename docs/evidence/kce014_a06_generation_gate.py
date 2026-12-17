import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'tests')]

from test_basic_memory import FileBackend, document
from test_foundation import note
from kce_core.errors import KCEError
from kce_core.harness import HarnessGateway, TOOL_SCHEMAS
from kce_core.knowledge import KnowledgeAdapter
from kce_core.publication.authority import PublicationAuthority
from kce_core.publication.io import publication_state_snapshot
from kce_core.router import KnowledgeRouter
from kce_core.wiki import WikiService


class SyntheticIndex:
    def __init__(self):
        self.process = 1
        self.generation = 0
        self.valid = False
        self.publication = None

    def identity(self):
        return self.process, self.generation, self.valid, self.publication

    def validate(self, publication):
        self.generation += 1
        self.publication = publication
        self.valid = True


class TrialGate:
    def __init__(self, authority, index):
        self.authority, self.index = authority, index
        self.ticket = None
        self.refusals = []

    def publication(self):
        state, digest = publication_state_snapshot(self.authority.root / '.knowledge/publications.json')
        return state['access_epoch'], digest

    def verify(self, phase):
        current = self.publication()
        if (self.ticket is None or not self.index.valid
                or self.index.publication != current
                or self.ticket != (current, self.index.identity())):
            self.refusals.append(phase)
            raise KCEError('CONFLICT', '合成代际证明已失效')

    def validate(self):
        current = self.publication()
        self.index.validate(current)
        self.ticket = current, self.index.identity()

    @contextmanager
    def scope(self):
        self.verify('entry')
        ticket = self.ticket
        with self.authority.read_scope() as final_paths:
            def finish():
                if self.ticket != ticket:
                    self.refusals.append('return')
                    raise KCEError('CONFLICT', '读取期间合成票据替换')
                self.verify('return')
                final_paths()
            yield finish
            finish()


async def main():
    base = ROOT / 'runtime/kce014' / ('a06-generation-gate-' + uuid4().hex[:12])
    vault = base / 'vault'
    (vault / 'inbox').mkdir(parents=True, exist_ok=False)
    (vault / 'wiki').mkdir()
    authority = PublicationAuthority.bootstrap(vault, 'demo')
    backend = FileBackend(vault)
    draft = vault / 'inbox/proposal.md'
    draft.write_text(document(note() | {'embed': False},
                     '\n## Quick Knowledge\n\nsyntheticgenerationmarker\n'), encoding='utf-8')

    async def indexer():
        pass

    async def publish(previous=None):
        kwargs = {} if previous is None else dict(asset_id=previous['id'], expected_revision=previous['revision'],
                                                expected_checksum=previous['checksum'])
        candidate = authority.prepare('inbox/proposal.md', 'wiki/seed.md', normalizer=lambda root: None, **kwargs)
        return await authority.approve(candidate['candidate_id'], candidate['sha256'], indexer=indexer, backend=backend)

    first = await publish()
    index = SyntheticIndex()
    gate = TrialGate(authority, index)
    adapter = KnowledgeAdapter(vault, 'demo', backend, authority.lookup)
    router = KnowledgeRouter(WikiService(adapter))
    policy = dict(version=1, domain_id='demo', harness='codex', harness_version='test-1',
                  model_provider=None, allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope='personal')
    gateway = HarnessGateway(router, policy_lookup=lambda: policy, domain_id='demo', harness='codex',
                             harness_version='test-1', model_provider=None, allowed_model_providers=(), read_scope=gate.scope)
    checks, rows = {}, []

    async def ordinary_search(query):
        return dict(paths=[] if query == 'absent' else ['wiki/seed.md'], has_more=False)

    backend.search = ordinary_search

    async def expect(name, query, expected):
        prior_refusals = len(gate.refusals)
        response = await gateway.call('kb_search', dict(query=query))
        error = response.get('error', {}).get('code')
        phases = gate.refusals[prior_refusals:]
        checks[name] = response['ok'] is expected
        if not expected:
            checks[name + '_no_data'] = 'data' not in response
            expected_phase = 'return' if name.startswith('inflight_') else 'entry'
            checks[name + '_gate_reason_confirmed'] = error == 'CONFLICT' and expected_phase in phases
        rows.append(dict(name=name, ok=response['ok'], error=error, refusal_phases=phases))
        assert checks[name], response
        return response

    await expect('missing_proof_refused', 'absent', False)
    gate.validate()
    checks['valid_hit_returned'] = bool((await expect('initial_valid_read', 'syntheticgenerationmarker', True))['data']['hits'])

    async def race(name, query, mutation):
        started, released = asyncio.Event(), asyncio.Event()
        async def paused(query):
            started.set()
            await released.wait()
            return await ordinary_search(query)
        backend.search = paused
        pending = asyncio.create_task(expect(name, query, False))
        try:
            await asyncio.wait_for(started.wait(), 30)
            result = mutation()
            if asyncio.iscoroutine(result):
                await result
        finally:
            released.set()
        try:
            await pending
        finally:
            backend.search = ordinary_search

    await race('inflight_empty_index_invalidated', 'absent', lambda: setattr(index, 'valid', False))
    gate.validate()
    await expect('revalidated_empty_restored', 'absent', True)
    index.process += 1
    await expect('restarted_index_old_ticket_refused', 'absent', False)
    gate.validate()
    await expect('restarted_index_revalidation_restored', 'absent', True)
    second = None
    async def revision():
        nonlocal second
        second = await publish(first)
    await race('inflight_publication_switch_refused', 'syntheticgenerationmarker', revision)
    checks['publication_epoch_monotonic'] = second['access_epoch'] > first['access_epoch']
    gate.validate()
    updated = await expect('published_version_revalidation_restored', 'syntheticgenerationmarker', True)
    checks['recovered_hit_matches_active_version'] = [
        (hit['id'], hit['revision'], hit['checksum'], hit['access_epoch']) for hit in updated['data']['hits']
    ] == [(second['id'], second['revision'], second['checksum'], second['access_epoch'])]
    await race('inflight_revocation_refused', 'syntheticgenerationmarker',
               lambda: authority.revoke(second['id'], expected_revision=second['revision']))
    gate.validate()
    restored = await expect('revalidated_revocation_remains_empty', 'syntheticgenerationmarker', True)
    checks['revoked_hit_not_restored_by_index_revalidation'] = restored['data']['hits'] == []
    assert all(checks.values()), checks
    report = dict(task='KCE-014', design='ADR-051', at=datetime.now(timezone.utc).isoformat(), fixture=str(base),
                  driver_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), checks=checks, rows=rows,
                  scope='真实PublicationAuthority文件发布/撤权、真实Gateway调用及异步在途屏障。索引生命周期证明为合成对象，FileBackend为合成实现，未认证真实BM索引故障、OS只读、快路性能或最终发送线性化。')
    with (base / 'report.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
