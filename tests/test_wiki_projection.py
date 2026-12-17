import hashlib
import json
import unittest
from unittest.mock import patch

from kce_core.router import terms
from kce_core.wiki import split_sections
from kce_core.wiki_projection import (
    MAX_PROJECTION_BYTES, compile_projection, decode_projection, encode_projection,
    verify_published_projection,
)


class WikiProjectionTests(unittest.TestCase):
    def compile(self, body):
        return compile_projection(metadata={"title": "Synthetic title"}, body=body,
                                  split_sections=split_sections, terms=terms)

    def test_ambiguous_or_unclosed_sections_disable_projection(self):
        for body in ("## Quick Knowledge\nOne\n## Quick Knowledge\nTwo",
                     "## Quick Knowledge\n```\nopen"):
            with self.subTest(body=body):
                self.assertIsNone(self.compile(body))

    def test_invalid_payloads_are_rejected(self):
        valid = dict(version=1, quick=None, terms=["a", "b"], detail_only_terms=["b"])
        cases = [valid | {"version": True}, valid | {"version": 2},
                 valid | {"quick": 7}, valid | {"terms": ["b", "a"]},
                 valid | {"terms": ["a", "a"]}, valid | {"terms": [False]},
                 valid | {"terms": [""]}, valid | {"detail_only_terms": ["c"]},
                 valid | {"extra": 0}, {}, [], None]
        for value in cases:
            with self.subTest(value=value):
                self.assertIsNone(decode_projection(json.dumps(value).encode()))
        for raw in (b'\xff', b'{"version":1,"version":1}', b'{}x',
                    b' ' * (MAX_PROJECTION_BYTES + 1), "{}"):
            with self.subTest(raw_type=type(raw)):
                self.assertIsNone(decode_projection(raw))

    def test_encoder_rejects_unsafe_values_and_budget(self):
        circular = {}
        circular["self"] = circular
        for value in ({1: "key"}, {"value": float("nan")}, {"value": float("inf")},
                      {"value": (1, 2)}, {"value": {1}}, {"value": "\ud800"},
                      {"value": "a" * MAX_PROJECTION_BYTES}, circular, []):
            with self.subTest(value_type=type(value)):
                self.assertIsNone(encode_projection(value))

    def test_full_text_terms_and_quick_round_trip(self):
        body = "## Quick Knowledge\nCommon summary\n## Detailed Wiki\nCommon deepneedle\n## Evidence\nProofneedle"
        projection = self.compile(body)
        self.assertEqual(projection["quick"], "Common summary")
        self.assertEqual(projection["terms"], sorted(terms("Synthetic title " + body)))
        self.assertEqual(projection["detail_only_terms"], ["deepneedle", "proofneedle"])
        self.assertEqual(decode_projection(encode_projection(projection)), projection)

    def test_missing_or_empty_quick_keeps_full_text_terms(self):
        for body in ("## Detailed Wiki\nDeepneedle", "## Quick Knowledge\n\n## Detailed Wiki\nDeepneedle"):
            projection = self.compile(body)
            self.assertIsNone(projection["quick"])
            self.assertIn("deepneedle", projection["terms"])
            self.assertIn("deepneedle", projection["detail_only_terms"])

    def test_encoder_supports_stable_outer_binding(self):
        left = {"binding": {"revision": 1, "domain": "合成"}, "projection": {"quick": None}}
        right = {"projection": {"quick": None}, "binding": {"domain": "合成", "revision": 1}}
        self.assertEqual(encode_projection(left), encode_projection(right))
        self.assertEqual(json.loads(encode_projection(left)), left)
        self.assertIsNone(decode_projection(encode_projection(left)))

    def test_published_projection_validates_bytes_and_exact_binding(self):
        binding = dict(domain_id="synthetic", revision=1, access_epoch=2,
                       source_refs=[dict(id="SRC-1", revision=1)])
        projection = self.compile("## Quick Knowledge\nFinding")
        raw = encode_projection(dict(binding=binding, projection=projection))
        checksum = hashlib.sha256(raw).hexdigest()
        with patch("kce_core.wiki_projection.json.loads", wraps=json.loads) as loads:
            self.assertEqual(verify_published_projection(raw, checksum=checksum, binding=binding), projection)
        self.assertEqual(loads.call_count, 1)
        self.assertIsNone(verify_published_projection(raw + b" ", checksum=checksum, binding=binding))
        self.assertIsNone(verify_published_projection(raw, checksum="0" * 64, binding=binding))
        for changed in (binding | {"domain_id": "other"}, binding | {"revision": 2},
                        binding | {"revision": True}, binding | {"revision": 1.0},
                        binding | {"source_refs": [dict(id="SRC-1", revision=True)]}):
            with self.subTest(binding=changed):
                self.assertIsNone(verify_published_projection(raw, checksum=checksum, binding=changed))

    def test_published_projection_rejects_invalid_outer_and_inner_values(self):
        projection = self.compile("## Quick Knowledge\nFinding")
        binding = dict(domain_id="synthetic", revision=1)
        envelope = dict(binding=binding, projection=projection)
        values = (envelope | {"extra": 1}, {"binding": binding},
                  envelope | {"binding": []}, envelope | {"projection": []},
                  envelope | {"projection": projection | {"version": True}},
                  envelope | {"projection": projection | {"quick": "\ud800"}},
                  envelope | {"projection": projection | {"terms": ["z", "a"]}})
        raws = [json.dumps(value).encode() for value in values]
        raws += [b'\xff', b'{}x', b'{"binding":{},"binding":{},"projection":{}}',
                 b'{"binding":{"revision":1,"revision":1},"projection":{}}',
                 b' ' * (MAX_PROJECTION_BYTES + 1)]
        for raw in raws:
            with self.subTest(raw_size=len(raw)):
                checksum = hashlib.sha256(raw).hexdigest()
                self.assertIsNone(verify_published_projection(raw, checksum=checksum, binding=binding))


if __name__ == "__main__":
    unittest.main()
