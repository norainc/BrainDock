"""原始控制字节的结构证明不得保留正文、可变对象或绕过新Schema。"""
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from kce_core import validation
from kce_core.errors import KCEError
from kce_core.publication.io import publication_state_snapshot


class PublicationRawValidationTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(version=1, domain_id="raw-proof", access_epoch=0, records={}, reviews=[])
        cache = getattr(validation, "_PUBLICATION_BYTES_SUCCESSES", None)
        if cache is not None:
            cache.clear()

    def snapshot(self, raw):
        function = getattr(validation, "validated_publication_json", None)
        self.assertIsNotNone(function, "需要从同一份严格JSON原始字节创建新对象和结构证明")
        return function(raw)

    def test_raw_sha_and_mutable_object_are_separate(self):
        raw = json.dumps(self.state).encode()
        first, digest = self.snapshot(raw)
        self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
        first["domain_id"] = "FORGED_IN_MEMORY_STATE"
        second, _ = self.snapshot(raw)
        self.assertEqual(second, self.state)
        self.assertIsNot(first, second)
        whitespace, changed_digest = self.snapshot(raw+b"\n")
        self.assertEqual(whitespace, self.state)
        self.assertNotEqual(changed_digest, digest)
        with self.assertRaises(KCEError):
            self.snapshot(self.state)

    def test_duplicate_and_nonfinite_json_are_rejected_before_permissive_schema(self):
        with patch.object(validation, "_schema_source", return_value=b'{"type":"object"}'):
            for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}',
                        b'{"x":-Infinity}', b'{"x":1e999}', b'{"x":-1e999}'):
                with self.subTest(raw=raw), self.assertRaises(KCEError):
                    self.snapshot(raw)

    def test_new_schema_bytes_invalidate_previous_success(self):
        raw = json.dumps(self.state).encode()
        self.snapshot(raw)
        schema = json.loads((validation.SPEC_ROOT / "publication-state.schema.json").read_bytes())
        schema["required"].append("new_missing_field")
        with patch.object(validation, "_schema_source", return_value=json.dumps(schema).encode()):
            with self.assertRaises(KCEError):
                self.snapshot(raw)

    def test_exact_strict_byte_proof_skips_hooks_but_returns_fresh_object(self):
        raw = json.dumps(self.state).encode()
        self.snapshot(raw)
        original = json.loads
        with patch.object(validation.json, 'loads', wraps=original) as decoder:
            value, _ = self.snapshot(raw)
        self.assertEqual(value, self.state)
        self.assertNotIn('object_pairs_hook', decoder.call_args_list[0].kwargs)
        # 有效前缀、重复键、非有限数值都不能继承另一个SHA的严格解析证明。
        for changed in (raw+b' ', b'{"version":1,"version":1}', b'{"version":1,"x":NaN}'):
            with patch.object(validation.json, 'loads', wraps=original) as decoder:
                try:
                    self.snapshot(changed)
                except KCEError:
                    pass
            self.assertIn('object_pairs_hook', decoder.call_args_list[0].kwargs)

    def test_external_schema_refs_refuse_without_resolution(self):
        with patch.object(validation, "_schema_source", return_value=b'{"$ref":"https://example.invalid/no-fetch"}'), patch.object(
                validation, "Draft202012Validator", side_effect=AssertionError("external resolution forbidden")):
            with self.assertRaises(KCEError):
                self.snapshot(json.dumps(self.state).encode())

    def test_proof_is_bounded_and_retains_no_private_metadata(self):
        for index in range(45):
            state = self.state | dict(domain_id="RAW_CONTROL_CANARY_"+str(index))
            self.snapshot(json.dumps(state).encode())
        cache = validation._PUBLICATION_BYTES_SUCCESSES
        self.assertLessEqual(len(cache), 32)
        self.assertTrue(all(value is None for value in cache.values()))
        self.assertNotIn("RAW_CONTROL_CANARY", repr(cache))

    def test_byte_budget_and_non_object_root_fail_closed(self):
        for raw in (b" "*(8*1024*1024+1), b"[]", b"null", bytearray(b"{}")):
            with self.subTest(kind=type(raw).__name__), self.assertRaises(KCEError):
                self.snapshot(raw)

    def test_parser_failure_and_future_version_keep_control_error_contract(self):
        for raw in (b"{", b'{"version":1,"version":1}', b"\xff", b"[]"):
            with self.subTest(raw=raw), patch.object(Path, "open", side_effect=lambda *a, **k: io.BytesIO(raw)):
                with self.assertRaises(KCEError) as error:
                    publication_state_snapshot(Path("unused-control.json"))
                self.assertEqual(error.exception.code, "UNAVAILABLE")
        with self.assertRaises(KCEError) as future:
            self.snapshot(json.dumps(self.state | dict(version=2)).encode())
        self.assertEqual(future.exception.code, "UNSUPPORTED")
        with self.assertRaises(KCEError) as malformed_structure:
            self.snapshot(json.dumps(self.state | dict(access_epoch="wrong-type")).encode())
        self.assertEqual(malformed_structure.exception.code, "INVALID_ARGUMENT")


if __name__ == "__main__":
    unittest.main()
