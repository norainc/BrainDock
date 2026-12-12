"""完整请求只读作用域不能共享权限或漏掉最后控制变化。"""
import asyncio
from contextvars import copy_context
import json
import unittest
from types import MappingProxyType
from unittest.mock import patch

from kce_core.errors import KCEError
import test_publication as fixture
import test_harness as harness_fixture
from kce_core.publication.authority import PublicationAuthority


class AuthorityReadScopeTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixture.PublicationTests.setUp
    prepare = fixture.PublicationTests.prepare
    publish = fixture.PublicationTests.publish
    index = fixture.PublicationTests.index

    async def test_lookup_input_snapshot_is_deeply_frozen_and_scope_owned(self):
        self.draft.write_bytes(fixture.document(fixture.note() | {'id': 'KB-DRAFT-001', 'embed': False,
            'related': [{'target': 'KB-UNKNOWN', 'type': 'depends_on'}]}).encode('utf-8'))
        approved = await self.publish()
        with patch.object(self.authority, '_state', wraps=self.authority._state) as reads:
            with self.authority.read_scope() as final_paths:
                for _ in range(4):
                    self.assertIsNotNone(self.authority.lookup(approved['id']))
                context = self.authority._owned_read_context()
                frozen = context.get('lookup_snapshot')
                self.assertIsInstance(frozen, MappingProxyType)
                record = frozen['records'][approved['id']]
                for target, key in ((frozen, 'records'), (record, 'id')):
                    with self.assertRaises(TypeError):
                        target[key] = 'FORGED'
                self.assertIsInstance(record['source_refs'], tuple)
                self.assertIsInstance(record['related'], tuple)
                with self.assertRaises(TypeError):
                    record['related'][0]['target'] = 'FORGED'
                if record['source_refs']:
                    with self.assertRaises(TypeError):
                        record['source_refs'][0]['id'] = 'FORGED'
                final_paths()
            self.assertNotIn('lookup_snapshot', context)
            self.assertLessEqual(reads.call_count, 3)

    async def test_lookup_snapshot_rechecks_raw_schema_and_body(self):
        import hashlib
        from kce_core import validation
        approved = await self.publish()
        with self.authority.read_scope():
            self.assertIsNotNone(self.authority.lookup(approved['id']))
            body = self.root / 'wiki/published.md'
            before = body.read_bytes()
            body.write_bytes(before+b'changed')
            self.assertIsNone(self.authority.lookup(approved['id']))
            body.write_bytes(before)
            self.assertIsNotNone(self.authority.lookup(approved['id']))
        original = (validation.SPEC_ROOT / 'publication-state.schema.json').read_bytes()
        with self.assertRaises(KCEError) as schema_changed:
            with self.authority.read_scope():
                with patch.object(validation, 'publication_schema_digest', return_value=hashlib.sha256(original+b' ').hexdigest()):
                    self.authority.lookup(approved['id'])
        self.assertEqual(schema_changed.exception.code, 'CONFLICT')
        with self.assertRaises(KCEError) as whitespace_changed:
            with self.authority.read_scope():
                path = self.root / '.knowledge/publications.json'
                path.write_bytes(path.read_bytes()+b' ')
                self.authority.lookup(approved['id'])
        self.assertEqual(whitespace_changed.exception.code, 'CONFLICT')

    async def test_final_paths_rejects_schema_change_after_last_lookup(self):
        from kce_core import validation
        approved = await self.publish()
        with self.assertRaises(KCEError) as changed:
            with self.authority.read_scope() as final_paths:
                self.assertIsNotNone(self.authority.lookup(approved['id']))
                with patch.object(validation, 'publication_schema_digest', return_value='changed-schema'):
                    final_paths()
        self.assertEqual(changed.exception.code, 'CONFLICT')

    async def test_lookup_snapshot_checks_lexical_root_before_resolution(self):
        import os
        from types import SimpleNamespace
        if os.name != 'nt':
            self.skipTest('实际Windows根大小写别名')
        approved = await self.publish()
        original = self.authority.root
        alias = original.with_name(original.name.upper())
        self.assertNotEqual(str(alias), str(original))
        self.authority.root = alias
        real_stat = os.lstat
        def metadata(path, *args, **kwargs):
            value = real_stat(path, *args, **kwargs)
            if str(path) == str(alias):
                return SimpleNamespace(st_mode=value.st_mode, st_file_attributes=value.st_file_attributes,
                                       st_reparse_tag=0xDEADBEEF)
            return value
        try:
            with self.assertRaises(KCEError) as error:
                with self.authority.read_scope():
                    with patch.object(os, 'lstat', side_effect=metadata):
                        self.authority.lookup(approved['id'])
            self.assertEqual(error.exception.code, 'FORBIDDEN')
        finally:
            self.authority.root = original

    async def test_lookup_snapshot_rejects_changed_controls_and_unknown_tags(self):
        import os
        from types import SimpleNamespace
        approved = await self.publish()
        state = self.root / '.knowledge/publications.json'
        policy = self.root / '.knowledge/review-policy.json'
        for path, raw in ((state, b'{'), (state, b'{"version":1,"version":1}'),
                          (state, b' '*(8*1024*1024+1)), (policy, policy.read_bytes()+b' ')):
            before = path.read_bytes()
            try:
                with self.subTest(path=path.name, size=len(raw)), self.assertRaises(KCEError):
                    with self.authority.read_scope():
                        path.write_bytes(raw)
                        self.authority.lookup(approved['id'])
            finally:
                path.write_bytes(before)
        real_stat = os.lstat
        for target in (state, self.root / '.knowledge', self.root, self.root.parent):
            def metadata(path, *args, **kwargs):
                value = real_stat(path, *args, **kwargs)
                if str(path) == str(target):
                    return SimpleNamespace(st_mode=value.st_mode,
                        st_file_attributes=getattr(value, 'st_file_attributes', 0), st_reparse_tag=0xDEADBEEF)
                return value
            with self.subTest(component=target.name), self.assertRaises(KCEError) as changed:
                with self.authority.read_scope():
                    with patch.object(os, 'lstat', side_effect=metadata):
                        self.authority.lookup(approved['id'])
            self.assertEqual(changed.exception.code, 'FORBIDDEN')

    async def test_lookup_snapshot_rechecks_source_and_clears_nested_cancelled_contexts(self):
        source = await self.publish()
        self.draft.write_bytes(fixture.document(fixture.note() | {'id': 'KB-DRAFT-002', 'embed': False,
            'sources': [source['id']]}).encode('utf-8'))
        candidate = self.authority.prepare('inbox/proposal.md', 'wiki/dependent.md', normalizer=lambda vault: None)
        dependent = await self.publish(candidate)
        path = self.root / 'wiki/published.md'
        before = path.read_bytes()
        with self.authority.read_scope():
            self.assertIsNotNone(self.authority.lookup(dependent['id']))
            path.write_bytes(before+b'changed source')
            self.assertIsNone(self.authority.lookup(dependent['id']))
            path.write_bytes(before)
            path.rename(path.with_suffix('.retained'))
            self.assertIsNone(self.authority.lookup(dependent['id']))
            path.with_suffix('.retained').rename(path)
            outer = self.authority._owned_read_context()
            with self.assertRaises(ValueError):
                with self.authority.read_scope():
                    inner = self.authority._owned_read_context()
                    self.assertIsNot(inner['lookup_snapshot'], outer['lookup_snapshot'])
                    raise ValueError('synthetic')
            self.assertNotIn('lookup_snapshot', inner)
            self.assertIs(self.authority._owned_read_context(), outer)
        self.assertNotIn('lookup_snapshot', outer)
        contexts = []
        ready = asyncio.Event()
        async def wait():
            with self.authority.read_scope():
                contexts.append(self.authority._owned_read_context())
                ready.set()
                await asyncio.Future()
        task = asyncio.create_task(wait())
        await ready.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertNotIn('lookup_snapshot', contexts[0])
        self.assertNotIn('lookup_schema_sha', contexts[0])
    async def test_read_scope_reuses_only_whole_set_paths_and_resets(self):
        approved = await self.publish()
        identifier = approved["id"]
        scope = getattr(self.authority, "read_scope", None)
        self.assertIsNotNone(scope)
        original = self.authority._target
        with patch.object(self.authority, "_target", wraps=original) as targets:
            self.authority.lookup(identifier)
            self.authority.lookup(identifier)
            ordinary = targets.call_count
            targets.reset_mock()
            with scope() as final_paths:
                for _ in range(6):
                    self.assertIsNotNone(self.authority.lookup(identifier))
                final_paths()
            self.assertLess(targets.call_count, ordinary * 3)
        with patch.object(self.authority, "_target", side_effect=KCEError("FORBIDDEN", "path denied")):
            with self.assertRaises(KCEError):
                self.authority.lookup(identifier)

    async def test_control_change_rejects_the_whole_scope(self):
        approved = await self.publish()
        scope = getattr(self.authority, "read_scope", None)
        self.assertIsNotNone(scope)
        with self.assertRaises(KCEError) as changed:
            with scope():
                self.assertIsNotNone(self.authority.lookup(approved["id"]))
                self.authority.revoke(approved["id"], expected_revision=1)
                self.authority.lookup(approved["id"])
        self.assertEqual(changed.exception.code, "CONFLICT")

    async def test_scope_root_spelling_cannot_change_behind_control_proof(self):
        import os
        if os.name != "nt":
            self.skipTest("实际Windows目录大小写别名；不改文件系统设置")
        approved = await self.publish()
        original = self.authority.root
        alias = original.with_name(original.name.upper())
        if str(alias) == str(original) or not alias.is_dir():
            self.skipTest("当前目录未提供大小写别名")
        try:
            with self.assertRaises(KCEError) as changed:
                with self.authority.read_scope():
                    self.assertIsNotNone(self.authority.lookup(approved["id"]))
                    self.authority.root = alias
                    self.authority.lookup(approved["id"])
            self.assertEqual(changed.exception.code, "CONFLICT")
        finally:
            self.authority.root = original

    async def test_same_bytes_return_fresh_records_but_disk_consistency_stays_live(self):
        approved = await self.publish()
        with self.assertRaises(KCEError) as changed:
            with self.authority.read_scope():
                for _ in range(5):
                    self.assertIsNotNone(self.authority.lookup(approved["id"]))
                value = self.authority._state(_scope=True)
                value["records"][approved["id"]]["id"] = "KB-FORGED-IN-MEMORY"
                self.assertIsNotNone(self.authority.lookup(approved["id"]))
                path = self.root / ".knowledge/publications.json"
                value = json.loads(path.read_bytes())
                value["records"][approved["id"]]["id"] = "KB-FORGED-ON-DISK"
                path.write_text(json.dumps(value), encoding="utf-8")
                self.authority.lookup(approved["id"])
        self.assertEqual(changed.exception.code, "CONFLICT")
        with self.assertRaises(KCEError) as ordinary:
            self.authority.lookup(approved["id"])
        self.assertEqual(ordinary.exception.code, "UNAVAILABLE")

    async def test_child_task_and_copied_thread_context_keep_full_checks(self):
        approved = await self.publish()
        scope = getattr(self.authority, "read_scope", None)
        self.assertIsNotNone(scope)
        async def child():
            return self.authority.lookup(approved["id"])
        with scope():
            with patch.object(self.authority, "_target", side_effect=KCEError("FORBIDDEN", "path denied")):
                with self.assertRaises(KCEError):
                    await asyncio.create_task(child())
                with self.assertRaises(KCEError):
                    await asyncio.to_thread(copy_context().run, self.authority.lookup, approved["id"])

    async def test_policy_byte_change_and_final_scope_change_are_refused(self):
        approved = await self.publish()
        scope = getattr(self.authority, "read_scope", None)
        self.assertIsNotNone(scope)
        with self.assertRaises(KCEError) as changed:
            with scope():
                self.assertIsNotNone(self.authority.lookup(approved["id"]))
                path = self.root / ".knowledge/review-policy.json"
                path.write_bytes(path.read_bytes()+b"\n")
        self.assertEqual(changed.exception.code, "CONFLICT")

    async def test_nested_exception_and_cancellation_do_not_leave_scope(self):
        approved = await self.publish()
        with self.authority.read_scope():
            outer = self.authority._owned_read_context()
            with self.assertRaises(KCEError):
                with self.authority.read_scope():
                    raise KCEError("INVALID_ARGUMENT", "synthetic")
            self.assertIs(self.authority._owned_read_context(), outer)
        self.assertIsNone(self.authority._owned_read_context())
        ready = asyncio.Event()
        async def cancelled():
            with self.authority.read_scope():
                ready.set()
                try:
                    await asyncio.Future()
                finally:
                    self.assertIsNotNone(self.authority._owned_read_context())
        task = asyncio.create_task(cancelled())
        await ready.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(self.authority._owned_read_context())
        self.assertIsNotNone(self.authority.lookup(approved["id"]))

    async def test_other_authority_never_uses_this_scope(self):
        approved = await self.publish()
        other = PublicationAuthority(self.root, "demo")
        with self.authority.read_scope(), patch.object(other, "_target", side_effect=KCEError("FORBIDDEN", "synthetic")):
            with self.assertRaises(KCEError):
                other.lookup(approved["id"])


class GatewayScopeTests(unittest.IsolatedAsyncioTestCase):
    publish = harness_fixture.HarnessTests.publish
    async def asyncSetUp(self):
        await harness_fixture.HarnessTests.asyncSetUp(self)
        self.gateway._read_scope = self.authority.read_scope

    async def test_late_revoke_between_final_hits_refuses_the_whole_output(self):
        second = await self.publish(harness_fixture.fixture.BODY, "second", id="KB-SECOND")
        async def search(query):
            return dict(paths=["wiki/seed.md", "wiki/second.md"], has_more=False)
        self.backend.search = search
        original = self.gateway._check_knowledge
        def changed_between(hits):
            self.assertEqual(len(hits), 2)
            original(hits[:1])
            self.authority.revoke(hits[0]["id"], expected_revision=1)
            original(hits[1:])
        self.gateway._check_knowledge = changed_between
        result = await self.gateway.call("kb_search", dict(query="合成"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "CONFLICT")
        self.assertNotIn("合成结论", json.dumps(result, ensure_ascii=False))
        self.assertIsNone(self.authority._owned_read_context())

    async def test_full_path_failure_precedes_final_content_check(self):
        await self.publish(harness_fixture.fixture.BODY, "unselected", id="KB-UNSELECTED")
        original = self.gateway._check_knowledge
        checks = []
        def checked(hits):
            checks.append("final-content")
            return original(hits)
        self.gateway._check_knowledge = checked
        original_target = self.authority._target
        visits = 0
        def changed_target(relative, **kwargs):
            nonlocal visits
            if relative == "wiki/unselected.md":
                visits += 1
                if visits >= 2:
                    raise KCEError("FORBIDDEN", "synthetic late link")
            return original_target(relative, **kwargs)
        with patch.object(self.authority, "_target", side_effect=changed_target):
            result = await self.gateway.call("kb_read", dict(id=self.identifier))
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["code"], "FORBIDDEN")
        self.assertEqual(checks, [])
        self.assertIsNone(self.authority._owned_read_context())
