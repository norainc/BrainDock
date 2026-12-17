"""只读路径批次不得复用授权、链接结论或另一执行者的上下文。"""
import asyncio
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from kce_core.errors import KCEError
from kce_core.publication import authority as authority_module
import test_publication as fixture


@unittest.skipUnless(os.name == "nt", "Windows目录名称语义；其他平台保留原全路径实现")
class ReadPathPassTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixture.PublicationTests.setUp
    prepare = fixture.PublicationTests.prepare
    publish = fixture.PublicationTests.publish
    index = fixture.PublicationTests.index

    @contextmanager
    def owned_pass(self):
        factory = getattr(authority_module, "make_read_path_pass", None)
        self.assertIsNotNone(factory, "完整只读路径边界需要独立、可失效的有界批次")
        with self.authority.read_scope():
            context = self.authority._owned_read_context()
            batch = factory(self.root, owner=self.authority, context=context)
            self.assertIsNotNone(batch)
            previous = context.get("path_pass")
            context["path_pass"] = batch
            try:
                yield batch
                batch.verify()
            finally:
                batch.close()
                context["path_pass"] = previous

    async def test_exact_names_equal_original_and_aliases_use_original_semantics(self):
        await self.publish()
        (self.root / "wiki/ß.md").write_text("synthetic", encoding="utf-8")
        expected = {name: self.authority._target(name) for name in ("wiki/published.md", "WIKI/PUBLISHED.MD", "wiki/ss.md")}
        with self.owned_pass() as batch:
            for name, path in expected.items():
                self.assertEqual(self.authority._target(name, _path_pass=batch), path)
            self.assertNotEqual(self.authority._target("wiki/ss.md", _path_pass=batch), self.root / "wiki/ß.md")
        self.assertFalse(batch.active)
        with self.assertRaises(KCEError):
            self.authority._target("wiki/published.md", _path_pass=batch)

    async def test_exact_pass_key_uses_checked_names_without_reparsing_relative_path(self):
        await self.publish()
        (self.root / 'wiki/.md').write_text('synthetic', encoding='utf-8')
        with self.owned_pass() as batch, self.assertRaises(KCEError):
            self.authority._target('wiki/.md', _path_pass=batch, _return_key=True)
        for name in ('wiki/published.md', 'wiki/./published.md', 'wiki//published.md', r'wiki\published.md'):
            expected = self.authority._target(name)
            with self.owned_pass() as batch:
                with patch.object(Path, 'relative_to', side_effect=AssertionError('exact names already checked')):
                    actual, key = self.authority._target(name, _path_pass=batch, _return_key=True)
                self.assertEqual(actual, expected)
                self.assertEqual(key, 'wiki/published.md')

    async def test_exact_cache_keys_do_not_merge_distinct_case_directories(self):
        await self.publish()
        original_stat, original_scan = os.lstat, os.scandir
        upper, lower = str(self.root / "Wiki"), str(self.root / "wiki")
        def metadata(path, *args, **kwargs):
            value = original_stat(path, *args, **kwargs)
            if str(path) in (upper, lower):
                fields = {name: getattr(value, name) for name in (
                    "st_dev", "st_mode", "st_mtime_ns", "st_file_attributes", "st_reparse_tag",
                )}
                return SimpleNamespace(**fields, st_ino=100 if str(path) == upper else 200)
            return value
        @contextmanager
        def listing(path):
            if str(path) in (upper, lower):
                yield iter([SimpleNamespace(name="One.md" if str(path) == upper else "Two.md")])
            else:
                with original_scan(path) as entries:
                    yield entries
        # 控制流mock不同目录身份；不更改NTFS大小写敏感设置，也不冒称物理攻击实测。
        with patch("os.lstat", side_effect=metadata), patch("os.scandir", side_effect=listing):
            with self.owned_pass() as batch:
                self.assertEqual(batch._parent(Path(upper)).st_ino, 100)
                self.assertEqual(batch._parent(Path(lower)).st_ino, 200)
                self.assertEqual(set(batch._names(Path(upper))), {"One.md"})
                self.assertEqual(set(batch._names(Path(lower))), {"Two.md"})

    async def test_actual_short_alias_falls_back_and_duplicate_target_is_rejected(self):
        first = await self.publish()
        api = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
        api.argtypes, api.restype = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD], wintypes.DWORD
        buffer = ctypes.create_unicode_buffer(32768)
        path = self.root / "wiki/published.md"
        length = api(str(path), buffer, len(buffer))
        if not 0 < length < len(buffer) or Path(buffer.value).name == path.name:
            self.skipTest("该卷未提供实际8.3别名，不修改系统设置")
        alias = "wiki/"+Path(buffer.value).name
        with self.owned_pass() as batch:
            self.assertEqual(self.authority._target(alias, _path_pass=batch), self.authority._target("wiki/published.md"))
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/second.md", normalizer=lambda _: None)
        second = await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=self.index, backend=self.backend)
        control = self.root / ".knowledge/publications.json"
        state = json.loads(control.read_bytes())
        state["records"][second["id"]]["relative"] = alias
        control.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(KCEError) as duplicate:
            with self.authority.read_scope():
                self.authority.lookup(first["id"])
        self.assertEqual(duplicate.exception.code, "UNAVAILABLE")

    async def test_parent_replacement_is_detected_at_pass_end(self):
        await self.publish()
        with self.assertRaises(KCEError) as changed:
            with self.owned_pass() as batch:
                self.authority._target("wiki/published.md", _path_pass=batch)
                raw = (self.root / "wiki/published.md").read_bytes()
                (self.root / "wiki").rename(self.root / "preserved-wiki")
                (self.root / "wiki").mkdir()
                (self.root / "wiki/published.md").write_bytes(raw)
        self.assertEqual(changed.exception.code, "CONFLICT")
        self.assertFalse(batch.active)

    async def test_noncanonical_root_does_not_hide_observed_reparse(self):
        alias = self.root.with_name(self.root.name.upper())
        if str(alias) == str(self.root) or not alias.is_dir():
            self.skipTest("当前目录未提供大小写别名")
        original = os.lstat
        def metadata(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if str(path) == str(alias):
                fields = {name: getattr(value, name) for name in ("st_dev", "st_ino", "st_mode", "st_mtime_ns")}
                return SimpleNamespace(**fields, st_file_attributes=value.st_file_attributes | stat.FILE_ATTRIBUTE_REPARSE_POINT,
                                       st_reparse_tag=0xDEADBEEF)
            return value
        with patch("os.lstat", side_effect=metadata):
            with self.assertRaises(KCEError) as unsafe:
                authority_module.make_read_path_pass(alias, owner=self.authority, context={})
        self.assertEqual(unsafe.exception.code, "FORBIDDEN")

    async def test_root_identity_replacement_is_detected(self):
        nested = self.root / "nested-root"
        (nested / "wiki").mkdir(parents=True)
        (nested / "wiki/item.md").write_text("synthetic", encoding="utf-8")
        batch = authority_module.make_read_path_pass(nested, owner=self.authority, context={})
        self.assertIsNotNone(batch)
        try:
            batch.target("wiki/item.md")
            nested.rename(self.root / "preserved-nested-root")
            (nested / "wiki").mkdir(parents=True)
            (nested / "wiki/item.md").write_text("synthetic", encoding="utf-8")
            with self.assertRaises(KCEError) as changed:
                batch.verify()
            self.assertEqual(changed.exception.code, "CONFLICT")
        finally:
            batch.close()

    async def test_case_alias_duplicate_is_rejected_even_without_short_names(self):
        await self.publish()
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/second.md", normalizer=lambda _: None)
        second = await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=self.index, backend=self.backend)
        path = self.root / ".knowledge/publications.json"
        state = json.loads(path.read_bytes())
        state["records"][second["id"]]["relative"] = "WIKI/PUBLISHED.MD"
        path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(KCEError) as duplicate:
            with self.authority.read_scope():
                pass
        self.assertEqual(duplicate.exception.code, "UNAVAILABLE")

    async def test_ordinary_targets_and_writer_state_do_not_use_batch(self):
        await self.publish()
        original = self.authority._target
        with self.authority.read_scope():
            with patch.object(self.authority, "_target", wraps=original) as targets:
                self.authority._state()
                self.assertTrue(targets.call_args_list)
                self.assertTrue(all(not call.kwargs for call in targets.call_args_list))

    async def test_full_boundary_exception_closes_all_captured_passes(self):
        await self.publish()
        factory = authority_module.make_read_path_pass
        captured = []
        def failing(*args, **kwargs):
            batch = factory(*args, **kwargs)
            captured.append(batch)
            batch.verify = lambda: (_ for _ in ()).throw(KCEError("CONFLICT", "synthetic final metadata failure"))
            return batch
        with patch.object(authority_module, "make_read_path_pass", side_effect=failing):
            with self.assertRaises(KCEError):
                with self.authority.read_scope():
                    pass
        self.assertTrue(captured)
        self.assertTrue(all(not batch.active and not batch.parents and not batch.directories for batch in captured))
        self.assertIsNone(self.authority._owned_read_context())

    async def test_unknown_leaf_reparse_is_not_swallowed_by_fallback(self):
        await self.publish()
        original = os.lstat
        def metadata(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if Path(path) == self.root / "wiki/published.md":
                fields = {name: getattr(value, name) for name in ("st_dev", "st_ino", "st_mode", "st_mtime_ns")}
                return SimpleNamespace(**fields, st_file_attributes=value.st_file_attributes | stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return value
        with self.assertRaises(KCEError) as unsafe:
            with self.owned_pass() as batch:
                with patch("os.lstat", side_effect=metadata):
                    self.authority._target("wiki/published.md", _path_pass=batch)
        self.assertEqual(unsafe.exception.code, "FORBIDDEN")

    async def test_capacity_and_enumeration_failure_use_safe_original_path(self):
        await self.publish()
        expected = self.authority._target("wiki/published.md")
        with self.owned_pass() as batch:
            batch.max_entries = 0
            self.assertEqual(self.authority._target("wiki/published.md", _path_pass=batch), expected)
        with self.owned_pass() as batch:
            with patch("os.scandir", side_effect=PermissionError("synthetic listing unavailable")):
                self.assertEqual(self.authority._target("wiki/published.md", _path_pass=batch), expected)

    async def test_foreign_task_thread_owner_and_lexical_escapes_are_refused(self):
        await self.publish()
        with self.owned_pass() as batch:
            for name in ("../outside.md", "wiki/x.md:stream", "C:/outside.md", "wiki/CON.md", "wiki/x.md ", "wiki/x.md."):
                with self.assertRaises(KCEError):
                    self.authority._target(name, _path_pass=batch)
            async def child():
                return self.authority._target("wiki/published.md", _path_pass=batch)
            with self.assertRaises(KCEError):
                await asyncio.create_task(child())
            with self.assertRaises(KCEError):
                await asyncio.to_thread(self.authority._target, "wiki/published.md", _path_pass=batch)
            batch.owner = object()
            with self.assertRaises(KCEError):
                self.authority._target("wiki/published.md", _path_pass=batch)
            batch.owner = self.authority


if __name__ == "__main__":
    unittest.main()
