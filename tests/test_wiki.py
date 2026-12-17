"""Wiki 出口复用真实批准；所有夹具为合成数据，无模型调用。"""
import hashlib
from pathlib import Path
import tempfile
import unittest

from test_foundation import note
from test_basic_memory import FileBackend, document
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter, parse_note
from kce_core.publication.authority import PublicationAuthority
from kce_core.wiki import WikiService

ROOT = Path(__file__).resolve().parents[1]
BODY = "## Quick Knowledge\n合成结论。\n\n## Detailed Wiki\n合成细节与边界。\n\n## Evidence\nSRC-DEMO\n\n## Related\n无。"


class WikiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("inbox", "wiki"):
            (self.root / name).mkdir()
        self.authority = PublicationAuthority.bootstrap(self.root, "demo")
        self.backend = FileBackend(self.root)
        self.adapter = KnowledgeAdapter(self.root, "demo", self.backend, self.authority.lookup)
        self.service = WikiService(self.adapter)
        self.published = await self.publish(BODY)
        self.identifier = self.published["id"]
        self.refs = [dict(id=self.identifier, revision=1, checksum=self.published["checksum"])]

    async def publish(self, body, name="seed", **changes):
        path = self.root / ("inbox/" + name + ".md")
        path.write_bytes(document(note() | {"embed": False} | changes, body).encode("utf-8"))
        candidate = self.authority.prepare("inbox/" + name + ".md", "wiki/" + name + ".md", normalizer=lambda root: None)
        async def index():
            pass
        return await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=index, backend=self.backend)

    async def reject(self, code, awaitable):
        with self.assertRaises(KCEError) as result:
            await awaitable
        self.assertEqual(result.exception.code, code)

    async def test_unapproved_and_revoked_never_return_sections(self):
        await self.reject("FORBIDDEN", self.service.read("KB-UNKNOWN"))
        self.authority.revoke(self.identifier, expected_revision=1)
        for section in ("quick", "detail", "evidence", "full"):
            await self.reject("FORBIDDEN", self.service.read(self.identifier, section=section))

    async def test_external_change_and_backend_poison_are_refused(self):
        self.backend.poison = {"content": "FORGED_SECTION", "checksum": self.published["checksum"]}
        await self.reject("STALE_INDEX", self.service.read(self.identifier))
        self.backend.poison = None
        with (self.root / "wiki/seed.md").open("ab") as file:
            file.write(b"\nEXTERNAL")
        await self.reject("FORBIDDEN", self.service.read(self.identifier))

    async def test_sections_have_distinct_hashes_and_provenance(self):
        result = await self.service.read(self.identifier, revision=1)
        self.assertEqual(result["section"], "quick")
        self.assertIn("合成结论", result["content"])
        self.assertNotIn("合成细节", result["content"])
        self.assertEqual(result["checksum"], self.published["checksum"])
        self.assertEqual(result["section_checksum"], hashlib.sha256(result["content"].encode()).hexdigest())
        self.assertEqual(result["sources"], ["SRC-DEMO"])
        self.assertEqual(result["budget_method"], "utf8_bytes_upper_bound")
        self.assertFalse(result["truncated"])
        evidence = await self.service.read(self.identifier, section="evidence")
        self.assertIn("SRC-DEMO", evidence["content"])

    async def test_invalid_revision_and_budget_are_refused(self):
        for revision in (True, 0, "1"):
            await self.reject("INVALID_ARGUMENT", self.service.read(self.identifier, revision=revision))
        await self.reject("CONFLICT", self.service.read(self.identifier, revision=2))
        for budget in (True, 0, -1, 16001):
            await self.reject("INVALID_ARGUMENT", self.service.read(self.identifier, max_tokens=budget))
        await self.reject("BUDGET_EXCEEDED", self.service.read(self.identifier, section="full", max_tokens=1))
        await self.reject("INVALID_ARGUMENT", self.service.read(self.identifier, section="admin"))

    async def test_missing_section_falls_back_to_approved_body(self):
        # 使用独立 fixture 重新引导，避免改写已有批准。
        missing = self.root / "missing"
        missing.mkdir()
        (missing / "wiki").mkdir()
        (missing / "inbox").mkdir()
        authority = PublicationAuthority.bootstrap(missing, "demo")
        (missing / "inbox/note.md").write_bytes(document(note() | {"embed": False}, "# Plain\nSYNTHETIC_BODY").encode())
        candidate = authority.prepare("inbox/note.md", "wiki/note.md", normalizer=lambda root: None)
        async def index():
            pass
        backend = FileBackend(missing)
        result = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=index, backend=backend)
        service = WikiService(KnowledgeAdapter(missing, "demo", backend, authority.lookup))
        output = await service.read(result["id"])
        self.assertEqual(output["section"], "full")
        self.assertEqual(output["fallback_reason"], "section_missing")
        self.assertIn("SYNTHETIC_BODY", output["content"])

    async def test_fenced_headings_are_not_sections_and_duplicates_fail(self):
        from kce_core.wiki import split_sections
        for fence in ("```", "~~~"):
            body = "## Quick Knowledge\nA\n" + fence + "markdown\n## Evidence\nFAKE\n" + fence + "\n## Evidence\nREAL"
            sections = split_sections(body)
            self.assertEqual(sections["evidence"], "REAL")
            self.assertIn("FAKE", sections["quick"])
        with self.assertRaises(KCEError):
            split_sections("## Evidence\nA\n## Evidence\nB")
        with self.assertRaises(KCEError):
            split_sections("## Quick Knowledge\n```\nUNCLOSED")

    async def test_capture_and_distill_create_only_drafts_with_source_versions(self):
        metadata = note() | {"id": "KB-CAPTURE"}
        captured = await self.service.capture("inbox/captured.md", metadata, content="合成授权摘录。", source_refs=self.refs)
        self.assertEqual(captured["status"], "draft")
        self.assertIsNone(self.authority.lookup(captured["id"]))
        derived = await self.service.distill("inbox/derived.md", note() | {"id": "KB-DERIVED"},
            quick="合成结论", detail="合成边界", source_refs=self.refs)
        raw = (self.root / "inbox/derived.md").read_text(encoding="utf-8")
        meta, body = parse_note(raw)
        self.assertTrue(body.startswith("\n## Quick Knowledge\n"))
        self.assertEqual(meta["sources"], [self.identifier])
        self.assertEqual(meta["related"], [dict(type="derived_from", target=self.identifier, revision="1")])
        self.assertIn(self.refs[0]["checksum"], body)
        self.assertEqual(derived["source_refs"], self.refs)
        await self.reject("FORBIDDEN", self.service.read(derived["id"]))
        await self.reject("CONFLICT", self.service.distill("inbox/derived.md", note() | {"id": "KB-OTHER"}, quick="A", detail="B", source_refs=self.refs))

    async def test_source_contract_and_versions_fail_before_create(self):
        for refs, code in (([], "INVALID_ARGUMENT"), (self.refs * 2, "INVALID_ARGUMENT"),
                           ([self.refs[0] | {"revision": True}], "INVALID_ARGUMENT"),
                           ([self.refs[0] | {"revision": 2}], "CONFLICT"),
                           ([self.refs[0] | {"checksum": "0" * 64}], "CONFLICT"),
                           ([self.refs[0] | {"id": "KB-UNKNOWN"}], "FORBIDDEN")):
            await self.reject(code, self.service.distill("inbox/bad.md", note(), quick="A", detail="B", source_refs=refs))
        self.assertFalse((self.root / "inbox/bad.md").exists())

    async def test_revocation_during_capture_preserves_unapproved_draft(self):
        self.backend.after_create = lambda: self.authority.revoke(self.identifier, expected_revision=1)
        await self.reject("FORBIDDEN", self.service.capture("inbox/race.md", note() | {"id": "KB-RACE"}, content="A", source_refs=self.refs))
        self.assertTrue((self.root / "inbox/race.md").exists())
        self.assertIsNone(self.authority.lookup("KB-RACE"))

    async def test_invalid_target_and_generated_section_injection_refused(self):
        await self.reject("FORBIDDEN", self.service.capture("wiki/bad.md", note(), content="A", source_refs=self.refs))
        await self.reject("INVALID_ARGUMENT", self.service.distill("inbox/bad.md", note(), quick="A\n## Evidence\nFORGED", detail="B", source_refs=self.refs))
        self.assertFalse((self.root / "inbox/bad.md").exists())

    async def test_sensitive_source_cannot_be_downgraded(self):
        source = await self.publish(BODY, name="classified", id="KB-CLASSIFIED", scope="company", sensitivity="confidential")
        refs = [dict(id=source["id"], revision=1, checksum=source["checksum"])]
        await self.reject("FORBIDDEN", self.service.capture("inbox/downgrade.md", note(), content="A", source_refs=refs))

    async def test_unhashable_public_inputs_are_structured_errors(self):
        for section in ([], {}):
            await self.reject("INVALID_ARGUMENT", self.service.read(self.identifier, section=section))
        await self.reject("INVALID_ARGUMENT", self.service.capture("inbox/bad.md", note() | {"sensitivity": []}, content="A", source_refs=self.refs))

    async def test_revoke_after_section_extraction_refuses_output(self):
        from unittest.mock import patch
        from kce_core.wiki import split_sections
        def extract(body):
            result = split_sections(body)
            self.authority.revoke(self.identifier, expected_revision=1)
            return result
        with patch("kce_core.wiki.split_sections", side_effect=extract):
            await self.reject("FORBIDDEN", self.service.read(self.identifier))

    async def test_internal_projection_rejects_mismatched_parsed_snapshot(self):
        snapshot = await self.adapter.read(self.identifier)
        metadata, body = parse_note(snapshot["content"])
        parsed = (snapshot, snapshot["content"], metadata, body)
        with self.assertRaises(KCEError) as error:
            self.service._project(dict(snapshot), _parsed=parsed)
        self.assertEqual(error.exception.code, "STALE_INDEX")
        snapshot["content"] += "\nchanged"
        with self.assertRaises(KCEError) as error:
            self.service._project(snapshot, _parsed=parsed)
        self.assertEqual(error.exception.code, "STALE_INDEX")

    async def test_compiled_quick_preserves_output_and_explicit_deep_reads(self):
        from unittest.mock import patch
        from kce_core.router import terms
        from kce_core.wiki import split_sections
        from kce_core.wiki_projection import compile_projection

        expected = {section: await self.service.read(self.identifier, section=section)
                    for section in ("quick", "detail", "evidence", "full")}
        original = self.adapter.read_with_projection

        async def compiled(identifier, **options):
            snapshot, _ = await original(identifier, **options)
            metadata, body = parse_note(snapshot["content"])
            return snapshot, compile_projection(metadata=metadata, body=body,
                split_sections=split_sections, terms=terms)

        with patch.object(self.adapter, "read_with_projection", side_effect=compiled):
            with patch("kce_core.wiki.split_sections", side_effect=AssertionError("duplicate section parse")):
                self.assertEqual(await self.service.read(self.identifier), expected["quick"])
            for section in ("detail", "evidence", "full"):
                self.assertEqual(await self.service.read(self.identifier, section=section), expected[section])
            await self.reject("BUDGET_EXCEEDED", self.service.read(self.identifier, max_tokens=1))
            with patch.object(self.adapter, "read_with_projection", side_effect=AssertionError("unexpected projection read")):
                for section in ("detail", "evidence", "full"):
                    self.assertEqual(await self.service.read(self.identifier, section=section), expected[section])
            self.authority.revoke(self.identifier, expected_revision=1)
            await self.reject("FORBIDDEN", self.service.read(self.identifier))

    async def test_missing_compiled_quick_preserves_full_body_fallback(self):
        from unittest.mock import patch
        from kce_core.router import terms
        from kce_core.wiki import split_sections
        from kce_core.wiki_projection import compile_projection

        published = await self.publish("## Detailed Wiki\nSYNTHETIC_BODY", "detail-only")
        expected = await self.service.read(published["id"])
        original = self.adapter.read_with_projection

        async def compiled(identifier, **options):
            snapshot, _ = await original(identifier, **options)
            metadata, body = parse_note(snapshot["content"])
            return snapshot, compile_projection(metadata=metadata, body=body,
                split_sections=split_sections, terms=terms)

        with patch.object(self.adapter, "read_with_projection", side_effect=compiled):
            self.assertEqual(await self.service.read(published["id"]), expected)
        self.assertEqual(expected["section"], "full")
        self.assertEqual(expected["fallback_reason"], "section_missing")

    async def test_compiled_projection_is_bound_to_snapshot_object_and_content(self):
        snapshot = await self.adapter.read(self.identifier)
        projection = (snapshot, snapshot["content"], {"quick": "compiled"})
        with self.assertRaises(KCEError) as error:
            self.service._project(dict(snapshot), _projection=projection)
        self.assertEqual(error.exception.code, "STALE_INDEX")
        snapshot["content"] += "\nchanged"
        with self.assertRaises(KCEError) as error:
            self.service._project(snapshot, _projection=projection)
        self.assertEqual(error.exception.code, "STALE_INDEX")
    async def test_dependent_wiki_section_refuses_revoked_source(self):
        derived = await self.service.distill("inbox/derived.md", note() | {"id": "KB-DEPENDENT"}, quick="A", detail="B", source_refs=self.refs)
        candidate = self.authority.prepare("inbox/derived.md", "wiki/derived.md", normalizer=lambda root: None)
        async def index():
            pass
        published = await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=index, backend=self.backend)
        self.assertEqual((await self.service.read(published["id"]))["content"], "A")
        self.authority.revoke(self.identifier, expected_revision=1)
        await self.reject("FORBIDDEN", self.service.read(published["id"], section="evidence"))

