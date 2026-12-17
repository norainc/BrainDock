"""Router 合成权限负测；复用真实批准夹具。"""
from datetime import datetime, timezone
import unittest

import test_wiki as fixture
from kce_core.errors import KCEError
from kce_core.router import KnowledgeRouter


class RouterTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish
    reject = fixture.WikiTests.reject
    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        self.rows = ["wiki/seed.md"]
        self.search_calls = []
        async def search(query):
            self.search_calls.append(query)
            return dict(paths=list(self.rows), has_more=False)
        self.backend.search = search
        self.router = KnowledgeRouter(self.service, clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))

    async def test_router_unapproved_revoked_and_pollution(self):
        self.rows += ["../../outside.md", "inbox/missing.md"]
        result = await self.router.search("合成")
        self.assertEqual(len(result["hits"]), 1)
        self.authority.revoke(self.identifier, expected_revision=1)
        self.rows = ["wiki/seed.md"]
        result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["reason"], "no_match")

    async def test_router_no_answer_and_invalid_budget(self):
        result = await self.router.search("unrelatedxyz")
        self.assertEqual(result["hits"], [])
        for value in (0, True, [], 16001):
            await self.reject("INVALID_ARGUMENT", self.router.search("合成", budget_tokens=value))
        for value in ("", [], "x" * 1025):
            await self.reject("INVALID_ARGUMENT", self.router.search(value))
        result = await self.router.search("合成", budget_tokens=1)
        self.assertEqual(result["reason"], "budget_exceeded")
        self.assertTrue(result["partial"])

    async def test_search_projects_the_current_read_without_second_backend_read(self):
        original = self.backend.read
        reads = []
        async def counted(relative):
            reads.append(relative)
            return await original(relative)
        self.backend.read = counted
        result = await self.router.search("合成")
        self.assertEqual(len(result["hits"]), 1)
        self.assertEqual(reads, ["wiki/seed.md"])
        direct = await self.service.read(self.identifier)
        for key, value in direct.items():
            self.assertEqual(result["hits"][0][key], value)

    async def test_search_reuses_current_snapshot_parse_for_wiki_projection(self):
        from unittest.mock import patch
        from kce_core.router import parse_note
        from kce_core.wiki import split_sections
        direct = await self.service.read(self.identifier)
        with patch("kce_core.router.parse_note", wraps=parse_note) as parses, patch(
                "kce_core.wiki.parse_note", side_effect=AssertionError("duplicate projection parse")):
            result = await self.router.search("合成")
        self.assertEqual(parses.call_count, 2)
        self.assertEqual(set(result["hits"][0]), set(direct) | {"score", "relevance", "heat", "score_method"})
        for key, value in direct.items():
            self.assertEqual(result["hits"][0][key], value)

        def revoke(body):
            sections = split_sections(body)
            self.authority.revoke(self.identifier, expected_revision=1)
            return sections

        with patch("kce_core.wiki.split_sections", side_effect=revoke):
            result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["reason"], "stale_index")

    async def test_router_stale_and_unavailable_do_not_return_content(self):
        self.backend.poison = dict(content="UNAPPROVED")
        result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        self.assertTrue(result["partial"])
        async def broken(query):
            raise KCEError("UNAVAILABLE", "synthetic")
        self.backend.search = broken
        await self.reject("UNAVAILABLE", self.router.search("合成"))

    async def test_search_uses_full_projection_terms_and_quick_without_resplitting(self):
        from unittest.mock import patch
        from kce_core.knowledge import parse_note
        from kce_core.router import terms
        from kce_core.wiki import split_sections
        from kce_core.wiki_projection import compile_projection

        published = await self.publish(
            "## Quick Knowledge\n合成结论。\n\n## Detailed Wiki\nuniquedeepmarker\n", "deep")
        self.rows = ["wiki/deep.md"]
        expected = await self.router.search("uniquedeepmarker")
        original = self.adapter.read_with_projection

        async def compiled(identifier, **options):
            snapshot, _ = await original(identifier, **options)
            metadata, body = parse_note(snapshot["content"])
            projection = compile_projection(metadata=metadata, body=body,
                split_sections=split_sections, terms=terms)
            return snapshot, projection

        with patch.object(self.adapter, "read_with_projection", side_effect=compiled), patch(
                "kce_core.wiki.split_sections", side_effect=AssertionError("duplicate section parse")):
            result = await self.router.search("uniquedeepmarker")
        self.assertEqual(result["hits"], expected["hits"])
        self.assertEqual(len(result["hits"]), 1)
        self.assertEqual(result["hits"][0]["id"], published["id"])
        self.assertEqual(result["hits"][0]["relevance"], 1)

    async def test_router_expired_requires_explicit_evidence(self):
        published = await self.publish(fixture.BODY, "expired", id="KB-EXPIRED", review_after="2026-11-30")
        self.rows = ["wiki/expired.md"]
        result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["reason"], "evidence_required")
        evidence = await self.router.read(published["id"], section="evidence")
        self.assertIn("SRC-DEMO", evidence["content"])

    async def test_router_late_revoke_discards_previously_read_hit(self):
        second = await self.publish(fixture.BODY, "second", id="KB-SECOND")
        self.rows += ["wiki/second.md"]
        count = 0
        def late():
            nonlocal count
            count += 1
            if count == 2:
                self.authority.revoke(self.identifier, expected_revision=1)
        self.backend.after_read = late
        result = await self.router.search("合成")
        self.assertEqual([h["id"] for h in result["hits"]], [second["id"]])

    async def test_router_cold_exploration_and_event_failure(self):
        class BrokenCollector:
            def try_record(self, event):
                raise RuntimeError("sensitive must not escape")
        self.router.collector = BrokenCollector()
        result = await self.router.search("合成")
        self.assertEqual(result["hits"][0]["id"], self.identifier)
        self.assertIn("events_unavailable", result["degraded"])
        self.assertIsNone(result["hits"][0]["heat"])
        self.assertEqual(self.search_calls, ["合成"])

    async def test_router_exploration_slot_and_retrieved_does_not_heat(self):
        from kce_core.observatory.heat import HeatService
        from kce_core.observatory.store import EventStore, EventCollector
        runtime = self.root / "events"
        runtime.mkdir()
        store = EventStore(runtime, "demo", create=True)
        collector = EventCollector(store)
        self.adapter.event_collector = collector
        self.router.collector = collector
        self.router.heat = HeatService(store, "demo")
        all_ids = [self.identifier]
        for index in range(6):
            published = await self.publish(fixture.BODY, "extra" + str(index), id="KB-EXTRA-" + str(index))
            all_ids.append(published["id"])
            self.rows.append("wiki/extra" + str(index) + ".md")
        # 使纯相关性首选保持冷态，其余六篇真实事件达到 hot；普通排序会挤掉它。
        cold_id = min(all_ids)
        for identifier in all_ids:
            if identifier == cold_id:
                continue
            for index in range(8):
                store.append(dict(event_id="evt-" + identifier + str(index), request_id="req-" + identifier + str(index),
                    domain="demo", harness="test", event_type="knowledge.applied", asset_kind="knowledge",
                    asset_id=identifier, revision="1", occurred_at=store._now().isoformat(), evidence_kind="observed", result_code="ok"))
        self.router.clock = store.clock
        result = await self.router.search("合成")
        self.assertEqual(len(result["hits"]), 5)
        self.assertIn(min(all_ids), [hit["id"] for hit in result["hits"]])
        now = store._now()
        from datetime import timedelta
        events = store.read_events((now - timedelta(days=1)).isoformat(), (now + timedelta(seconds=1)).isoformat())
        self.assertEqual(sum(e["event_type"] == "knowledge.searched" for e in events), 1)
        self.assertEqual(sum(e["event_type"] == "knowledge.retrieved" for e in events), 5)
        self.assertFalse(any(e["event_type"] == "knowledge.read" for e in events))
        values = self.router.heat.snapshot(now)
        self.assertEqual(sum(value.known and value.heat >= 0.75 for value in values.values()), 6)
        self.assertFalse(values[(cold_id, "1")].known)
        self.assertIsNone(next(hit for hit in result["hits"] if hit["id"] == cold_id)["heat"])

    async def test_router_grant_failure_is_not_no_match(self):
        def unavailable(identifier):
            raise OSError("sensitive authority path")
        self.adapter.grant_lookup = unavailable
        await self.reject("UNAVAILABLE", self.router.search("合成"))

    async def test_heat_failure_degrades_but_wrong_domain_never_does(self):
        class Heat:
            domain_id = "demo"
            def snapshot(inner, as_of):
                raise KCEError("UNAVAILABLE", "synthetic missing or corrupt store")
        self.router.heat = Heat()
        result = await self.router.search("合成")
        self.assertEqual(len(result["hits"]), 1)
        self.assertIn("heat_unavailable", result["degraded"])
        Heat.domain_id = "another"
        with self.assertRaises(KCEError) as caught:
            KnowledgeRouter(self.service, heat=Heat())
        self.assertEqual(caught.exception.code, "FORBIDDEN")

    async def test_source_revocation_filters_derived_search_hit(self):
        derived = await self.publish(fixture.BODY, "derived", id="KB-DERIVED", sources=[self.identifier])
        self.rows = ["wiki/derived.md"]
        self.assertEqual((await self.router.search("合成"))["hits"][0]["id"], derived["id"])
        self.authority.revoke(self.identifier, expected_revision=1)
        self.assertEqual((await self.router.search("合成"))["hits"], [])

    async def test_event_time_revoke_remains_unknown_and_never_leaks(self):
        recorded = []
        class Collector:
            def try_record(inner, event):
                recorded.append(event)
                if event["event_type"] == "knowledge.retrieved":
                    self.authority.revoke(self.identifier, expected_revision=1)
                return True
        self.router.collector = Collector()
        result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        attempts = [row for row in recorded if row["event_type"] == "knowledge.retrieved"]
        self.assertEqual([row["result_code"] for row in attempts], ["unknown"])

    async def test_search_contract_ignores_untrusted_content(self):
        from kce_core.adapters.basic_memory import BasicMemoryMCP
        from kce_core.adapters.search import search_paths
        self.assertEqual(search_paths(dict(results=[dict(file_path="wiki/x.md", content="untrusted", score=999)], has_more=False)),
            dict(paths=["wiki/x.md"], has_more=False))
        for payload in ({}, dict(results=[{}], has_more=False), dict(results=[], has_more=1)):
            with self.assertRaises(KCEError):
                search_paths(payload)
        class Session:
            async def call_tool(inner, name, args):
                self.assertEqual(name, "bm_search")
                self.assertEqual(args, dict(query="cold", project="bound", output_format="json", mode="text", items=["note"], compact=True, page=1, page_size=30))
                class Result:
                    is_error = False
                    structured_content = dict(result=dict(results=[], has_more=False))
                return Result()
        self.assertEqual(await BasicMemoryMCP(Session(), project="bound").search("cold"), dict(paths=[], has_more=False))


if __name__ == "__main__":
    unittest.main()
