"""结构校验复用不能缓存授权、当前文件/路径或可变输入对象。"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker
from kce_core import validation
from kce_core.errors import KCEError
import test_publication as publication_fixture

ROOT = Path(__file__).resolve().parents[1]


class SchemaValidationReuseTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(version=1, domain_id="schema-cache-test", access_epoch=0, records={}, reviews=[])
        if hasattr(validation, "_SCHEMA_SUCCESSES"):
            validation._SCHEMA_SUCCESSES.clear()
        if hasattr(validation, "_EVENT_SCHEMA_SUCCESSES"):
            validation._EVENT_SCHEMA_SUCCESSES.clear()
        if hasattr(validation, "_EVENT_BLOCK_SUCCESSES"):
            validation._EVENT_BLOCK_SUCCESSES.clear()

    def test_identical_publication_structure_reuses_validation_not_mutable_value(self):
        schema = json.loads((validation.SPEC_ROOT / "publication-state.schema.json").read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        with patch.object(validation, "Draft202012Validator", return_value=validator), patch.object(
                validator.__class__, "iter_errors", wraps=validator.iter_errors) as errors:
            validation.validate_schema(self.state, "publication-state.schema.json")
            validation.validate_schema(deepcopy(self.state), "publication-state.schema.json")
            self.assertEqual(errors.call_count, 1)
        self.state["version"] = 2
        with self.assertRaises(KCEError):
            validation.validate_schema(self.state, "publication-state.schema.json")

    def test_schema_bytes_change_invalidates_previous_success(self):
        raw = (validation.SPEC_ROOT / "publication-state.schema.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            path = root / "publication-state.schema.json"
            path.write_text(raw, encoding="utf-8")
            with patch.object(validation, "SPEC_ROOT", root):
                validation.validate_schema(self.state, path.name)
                changed = json.loads(raw)
                changed["properties"]["domain_id"]["const"] = "another-domain"
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.assertRaises(KCEError):
                    validation.validate_schema(self.state, path.name)

    def test_tuple_or_nonstring_keys_cannot_be_coerced_to_valid_json(self):
        for changes in (dict(reviews=()), {1: "not-a-JSON-key"}):
            with self.subTest(changes=changes), self.assertRaises(KCEError):
                validation.validate_schema(self.state | changes, "publication-state.schema.json")

    def test_cache_is_bounded_and_contains_only_digests(self):
        for index in range(40):
            validation.validate_schema(self.state | dict(domain_id=f"RAW_PRIVATE_SCHEMA_CANARY_{index}"), "publication-state.schema.json")
        cache = getattr(validation, "_SCHEMA_SUCCESSES", {})
        self.assertTrue(cache)
        self.assertLessEqual(len(cache), 32)
        self.assertNotIn("RAW_PRIVATE_SCHEMA_CANARY", repr(cache))

    def test_repeated_event_structure_is_reused_but_domain_and_integer_checks_remain_live(self):
        from kce_core.observatory.events import validate_event
        event = dict(event_id="evt-schema-cache", request_id="req-schema-cache", domain="schema-cache-domain",
            harness="test", event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
            evidence_kind="observed", result_code="unknown")
        schema = json.loads((validation.SPEC_ROOT / "event.schema.json").read_text(encoding="utf-8"))
        with patch.object(validation, "Draft202012Validator", wraps=Draft202012Validator) as constructors:
            validation.validate_schema(event, "event.schema.json")
            validation.validate_schema(deepcopy(event), "event.schema.json")
            self.assertEqual(constructors.call_count, 1)
        with self.assertRaises(KCEError) as wrong_domain:
            validate_event(event, "other-domain")
        self.assertEqual(wrong_domain.exception.code, "FORBIDDEN")
        fractional_type = event | dict(latency_ms=1.0)
        validation.validate_schema(fractional_type, "event.schema.json")
        with self.assertRaises(KCEError) as invalid_integer:
            validate_event(fractional_type, event["domain"])
        self.assertEqual(invalid_integer.exception.code, "INVALID_ARGUMENT")

    def test_unused_external_reference_is_never_memoized(self):
        schema = json.loads((validation.SPEC_ROOT / "publication-state.schema.json").read_text(encoding="utf-8"))
        schema["$defs"]["unused"] = {"$ref": "file:///SYNTHETIC_UNUSED_SCHEMA"}
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            (root / "publication-state.schema.json").write_text(json.dumps(schema), encoding="utf-8")
            validator = Draft202012Validator(schema, format_checker=FormatChecker())
            with patch.object(validation, "SPEC_ROOT", root), patch.object(validation, "Draft202012Validator", return_value=validator), patch.object(
                    validator.__class__, "iter_errors", wraps=validator.iter_errors) as errors:
                validation.validate_schema(self.state, "publication-state.schema.json")
                validation.validate_schema(self.state, "publication-state.schema.json")
                self.assertEqual(errors.call_count, 2)

    def test_event_batch_reads_schema_at_both_boundaries_and_refuses_change(self):
        event = dict(event_id="evt-batch", request_id="req-batch", domain="batch-domain", harness="test",
            event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
            evidence_kind="observed", result_code="unknown")
        batch = getattr(validation, "event_schema_batch", None)
        self.assertIsNotNone(batch)
        with patch.object(validation, "_schema_source", wraps=validation._schema_source) as reads:
            with batch() as check:
                check(event)
                check(deepcopy(event))
            self.assertEqual(reads.call_count, 2)
        raw = (validation.SPEC_ROOT / "event.schema.json").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            path = root / "event.schema.json"
            path.write_text(raw, encoding="utf-8")
            with patch.object(validation, "SPEC_ROOT", root), self.assertRaises(KCEError) as changed:
                with batch() as check:
                    check(event)
                    path.write_text(raw+"\n", encoding="utf-8")
            self.assertEqual(changed.exception.code, "UNAVAILABLE")

    def test_event_batch_refuses_raw_line_ending_change(self):
        raw = (validation.SPEC_ROOT / "event.schema.json").read_bytes().replace(b"\r\n", b"\n")
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            path = root / "event.schema.json"
            path.write_bytes(raw)
            with patch.object(validation, "SPEC_ROOT", root), self.assertRaises(KCEError) as changed:
                with validation.event_schema_batch():
                    path.write_bytes(raw.replace(b"\n", b"\r\n"))
            self.assertEqual(changed.exception.code, "UNAVAILABLE")

    def test_batch_scan_does_not_evict_digests_before_their_turn(self):
        def event(index):
            return dict(event_id=f"evt-scan-{index}", request_id="req-scan", domain="scan-domain", harness="test",
                event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
                evidence_kind="observed", result_code="unknown")
        with validation.event_schema_batch() as check:
            for index in range(6, 1030):
                check(event(index))
        self.assertEqual(len(validation._EVENT_SCHEMA_SUCCESSES), 1024)
        with patch.object(validation, "Draft202012Validator", wraps=Draft202012Validator) as constructors:
            with validation.event_schema_batch() as check:
                for index in range(1030):
                    check(event(index))
            self.assertEqual(constructors.call_count, 6)
        self.assertEqual(len(validation._EVENT_SCHEMA_SUCCESSES), 1024)

    def test_block_proof_binds_frozen_rows_but_not_domain_or_integer_semantics(self):
        from kce_core.observatory.events import _validate_event
        row = dict(event_id="evt-block", request_id="req-block", domain="block-domain", harness="test",
            event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
            evidence_kind="observed", result_code="unknown", latency_ms=1.0)
        with validation.event_schema_batch() as check:
            frozen = check.check_rows([row])
            row["domain"] = "mutated-original"
            self.assertEqual(frozen[0]["domain"], "block-domain")
        with validation.event_schema_batch() as check:
            frozen = check.check_rows(frozen)
            for domain, code in (("another-domain", "FORBIDDEN"), ("block-domain", "INVALID_ARGUMENT")):
                with self.assertRaises(KCEError) as refused:
                    _validate_event(frozen[0], domain, lambda value: None)
                self.assertEqual(refused.exception.code, code)

    def test_block_proof_is_bounded_rejects_bad_rows_and_uses_complete_tail(self):
        rows = [dict(event_id=f"evt-block-{i}", request_id="req-block", domain="block-domain", harness="test",
            event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
            evidence_kind="observed", result_code="unknown") for i in range(65)]
        with validation.event_schema_batch() as check:
            frozen = check.check_rows(rows)
        self.assertEqual(len(frozen), 65)
        self.assertEqual(len(validation._EVENT_BLOCK_SUCCESSES), 2)
        rows[-1]["event_type"] = "INVALID"
        with self.assertRaises(KCEError):
            with validation.event_schema_batch() as check:
                check.check_rows(rows)
        for value in ([rows[0] | {1: "bad-key"}], [rows[0] | dict(asset_id=())],
                      [rows[0] | dict(event_id="x" * 5000)], [rows[0] | dict(latency_ms=float("inf"))],
                      [rows[0] | dict(harness="\ud800")]):
            with self.assertRaises(KCEError):
                with validation.event_schema_batch() as check:
                    check.check_rows(value)

    def test_block_cache_reuses_prefix_without_validating_original_rows_again(self):
        rows = [dict(event_id=f"evt-prefix-{i}", request_id="req-prefix", domain="prefix-domain", harness="test",
            event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
            evidence_kind="observed", result_code="unknown") for i in range(1030)]
        with validation.event_schema_batch() as check:
            check.check_rows(rows)
        validation._EVENT_SCHEMA_SUCCESSES.clear()
        with patch.object(validation, "Draft202012Validator", wraps=Draft202012Validator) as constructors:
            with validation.event_schema_batch() as check:
                check.check_rows(rows)
            self.assertEqual(constructors.call_count, 0)
        self.assertNotIn("evt-prefix", repr(validation._EVENT_BLOCK_SUCCESSES))

    def test_block_cache_capacity_failure_and_external_reference_boundaries(self):
        def rows(start, count):
            return [dict(event_id=f"evt-capacity-{i}", request_id="req-capacity", domain="capacity-domain", harness="test",
                event_type="knowledge.searched", asset_kind="knowledge", occurred_at="2026-12-02T00:00:00Z",
                evidence_kind="observed", result_code="unknown") for i in range(start, start+count)]
        with validation.event_schema_batch() as check:
            check.check_rows(rows(0, 65*64))
        self.assertEqual(len(validation._EVENT_BLOCK_SUCCESSES), 64)
        validation._EVENT_BLOCK_SUCCESSES.clear()
        with self.assertRaises(KCEError):
            with validation.event_schema_batch() as check:
                check.check_rows(rows(0, 65))
                raise KCEError("FORBIDDEN", "synthetic semantic failure")
        self.assertEqual(len(validation._EVENT_BLOCK_SUCCESSES), 0)
        schema = json.loads((validation.SPEC_ROOT / "event.schema.json").read_bytes())
        schema["$defs"] = dict(unused={"$ref": "file:///SYNTHETIC_UNUSED_EVENT_SCHEMA"})
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            (root / "event.schema.json").write_text(json.dumps(schema), encoding="utf-8")
            with patch.object(validation, "SPEC_ROOT", root):
                with validation.event_schema_batch() as check:
                    check.check_rows(rows(0, 65))
        self.assertEqual(len(validation._EVENT_BLOCK_SUCCESSES), 0)


class AuthorityFreshnessTests(unittest.IsolatedAsyncioTestCase):
    prepare = publication_fixture.PublicationTests.prepare
    publish = publication_fixture.PublicationTests.publish
    index = publication_fixture.PublicationTests.index

    async def asyncSetUp(self):
        publication_fixture.PublicationTests.setUp(self)
        self.approved = await self.publish()
        self.identifier = self.approved["id"]
        self.assertIsNotNone(self.authority.lookup(self.identifier))

    async def test_warm_structure_does_not_cache_file_or_revocation(self):
        published = self.root / "wiki/published.md"
        published.write_bytes(published.read_bytes()+b"UNAPPROVED_CACHE_BYPASS")
        self.assertIsNone(self.authority.lookup(self.identifier))
        self.authority.revoke(self.identifier, expected_revision=1)
        self.assertIsNone(self.authority.lookup(self.identifier))

    async def test_policy_and_path_checks_still_run_after_warm_structure(self):
        with patch.object(self.authority, "_target", side_effect=KCEError("FORBIDDEN", "synthetic path refused")):
            with self.assertRaises(KCEError) as error:
                self.authority.lookup(self.identifier)
            self.assertEqual(error.exception.code, "FORBIDDEN")
        path = self.root / ".knowledge/review-policy.json"
        policy = json.loads(path.read_bytes())
        path.write_text(json.dumps(policy | dict(domain_id="another-domain")), encoding="utf-8")
        with self.assertRaises(KCEError) as error:
            self.authority.lookup(self.identifier)
        self.assertEqual(error.exception.code, "FORBIDDEN")
