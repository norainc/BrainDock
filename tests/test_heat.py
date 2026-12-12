"""确定性热度：基于受信事件快照，不将曝光当作使用。"""
from datetime import datetime, timezone
import math
import unittest

from kce_core.errors import KCEError
from kce_core.observatory.heat import HeatService


AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


def event(event_id, *, request="req-1", asset="KB-1", revision="1", kind="knowledge.applied",
          evidence="observed", result="ok", occurred="2026-12-01T00:00:00Z", domain="demo"):
    return {"event_id": event_id, "request_id": request, "domain": domain, "harness": "test",
            "event_type": kind, "asset_kind": "knowledge", "asset_id": asset, "revision": revision,
            "occurred_at": occurred, "evidence_kind": evidence, "result_code": result,
            "latency_ms": None, "tokens_in": None, "tokens_out": None, "work_ref": None}


class Store:
    domain_id = "demo"

    def __init__(self, rows):
        self.rows = rows

    def read_events(self, start, end):
        lower, upper = datetime.fromisoformat(start.replace("Z", "+00:00")), datetime.fromisoformat(end.replace("Z", "+00:00"))
        return [row for row in self.rows if lower <= datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00")) < upper]


class HeatTests(unittest.TestCase):
    def snapshot(self, *rows):
        return HeatService(Store(list(rows)), "demo").snapshot(AS_OF)

    def test_retrieved_only_is_unknown_and_cannot_create_heat(self):
        result = self.snapshot(event("e1", kind="knowledge.retrieved"))[ ("KB-1", "1") ]
        self.assertFalse(result.known)
        self.assertEqual(result.heat, 0)

    def test_repeated_request_asset_revision_uses_maximum_contribution(self):
        result = self.snapshot(event("e1"), event("e2", kind="knowledge.read"))[ ("KB-1", "1") ]
        expected = math.log1p(2) / math.log1p(20)
        self.assertTrue(result.known)
        self.assertAlmostEqual(result.weighted_usage, 2)
        self.assertAlmostEqual(result.heat, expected)

    def test_decay_halves_weight_at_fourteen_days(self):
        result = self.snapshot(event("e1", occurred="2026-11-17T00:00:00Z"))[ ("KB-1", "1") ]
        self.assertAlmostEqual(result.weighted_usage, 1)

    def test_explicit_useful_has_weight_three_and_self_report_has_weight_one(self):
        explicit = event("e1", kind="knowledge.feedback", evidence="explicit_eval", result="useful")
        self.assertAlmostEqual(self.snapshot(explicit)[("KB-1", "1")].weighted_usage, 3)
        reported = event("e2", kind="knowledge.applied", evidence="self_report")
        self.assertAlmostEqual(self.snapshot(reported)[("KB-1", "1")].weighted_usage, 1)

    def test_same_request_keeps_only_maximum_contribution(self):
        rows = [event("e1"), event("e2", kind="knowledge.feedback", evidence="explicit_eval", result="useful")]
        result = self.snapshot(*rows)[("KB-1", "1")]
        self.assertAlmostEqual(result.weighted_usage, 3)

    def test_future_events_are_rejected(self):
        with self.assertRaises(KCEError) as caught:
            self.snapshot(event("e1", occurred="2026-12-02T00:00:00Z"))
        self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")

    def test_unsuccessful_reads_and_applications_never_count_as_usage(self):
        for kind in ("knowledge.read", "knowledge.applied"):
            for code in ("failed", "unknown", "denied", "cancelled", "timeout", "revoked"):
                result = self.snapshot(event("e1", kind=kind, result=code))[("KB-1", "1")]
                self.assertFalse(result.known, (kind, code))
                self.assertEqual(result.weighted_usage, 0)

    def test_wrong_domain_is_rejected(self):
        with self.assertRaises(KCEError) as caught:
            self.snapshot(event("e1", domain="other"))
        self.assertEqual(caught.exception.code, "FORBIDDEN")

    def test_conflicting_feedback_cancels_request_contribution(self):
        rows = (event("e1", kind="knowledge.feedback", evidence="explicit_eval", result="useful"),
                event("e2", kind="knowledge.feedback", evidence="explicit_eval", result="incorrect"))
        result = self.snapshot(*rows)[("KB-1", "1")]
        self.assertTrue(result.known)
        self.assertEqual(result.weighted_usage, 0)

    def test_explicit_negative_feedback_cancels_earlier_read_and_application(self):
        result = self.snapshot(event("e1"), event("e2", kind="knowledge.read"),
            event("e3", kind="knowledge.feedback", evidence="explicit_eval", result="incorrect"))[("KB-1", "1")]
        self.assertTrue(result.known)
        self.assertEqual(result.weighted_usage, 0)

    def test_revision_is_a_separate_heat_identity(self):
        result = self.snapshot(event("e1", revision="1"), event("e2", revision="2", occurred="2026-11-17T00:00:00Z"))
        self.assertEqual(set(result), {("KB-1", "1"), ("KB-1", "2")})
        self.assertNotEqual(result[("KB-1", "1")], result[("KB-1", "2")])


if __name__ == "__main__":
    unittest.main()
