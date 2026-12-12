"""Composer contract tests: synthetic capabilities only; nothing is executed."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest

import yaml

from kce_core.capabilities import build_registry, capability_snapshot
from kce_core.composer import CapabilityComposer
from kce_core.errors import KCEError
from kce_core.observatory.store import EventCollector, EventStore


ROOT = Path(__file__).resolve().parents[1]
NONE = dict(filesystem="none", network=False, database="none")
BASE_BUDGET = dict(max_skills=3, max_tools=3, context_units=4000, max_calls=8)


class ComposerContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifests = {}
        self.create("alpha", triggers=["alpha", "shared"])
        self.create("beta", triggers=["beta", "shared"])
        self.registry = self.registry_for()
        self.policy = self.make_policy()
        self.composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy))

    def create(self, slug, **changes):
        directory = self.root / slug
        directory.mkdir(exist_ok=True)
        body = (f"---\nname: {slug}\nversion: '0.1.0'\ndescription: Synthetic only\n---\n"
                f"Synthetic body for {slug}.\n")
        (directory / "SKILL.md").write_text(body, encoding="utf-8")
        manifest = dict(id="skill." + slug, name=slug, version="0.1.0", kind="skill", domain="demo",
            status="stable", description="Synthetic only", triggers=[slug], inputs=["fixture"], outputs=["report"],
            knowledge_refs=[], required_dependencies=[], optional_dependencies=[], permissions=copy.deepcopy(NONE),
            cost=dict(instruction_tokens=50, estimated_tool_calls=0), compatibility=dict(codex="supported"),
            source_ref="local-authored-synthetic:test", license="MIT", resources={},
            content_sha256=hashlib.sha256((directory / "SKILL.md").read_bytes()).hexdigest())
        manifest.update(changes)
        (directory / "capability.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        self.manifests[manifest["id"]] = manifest
        return manifest

    def registry_for(self):
        return build_registry(self.root, domain_id="synthetic-a", expected_snapshot=capability_snapshot(self.root))

    def make_policy(self, **changes):
        policy = dict(domain_id="synthetic-a", harness="codex", harness_version="synthetic-1",
            permissions=copy.deepcopy(NONE), approved_capabilities={key: item["version"]
                for key, item in self.manifests.items()}, allowed_licenses=["MIT"], model_provider=None,
            allowed_model_providers=[], access_epoch=1)
        policy.update(changes)
        return policy

    def reject(self, fn, *args, code=None, **kwargs):
        with self.assertRaises(KCEError) as caught:
            fn(*args, **kwargs)
        if code:
            self.assertEqual(caught.exception.code, code)

    def test_discovery_is_light_and_only_returns_approved_compatible_candidates(self):
        result = self.composer.discover("alpha", limit=10)
        self.assertEqual(result["mode"], "recommendation_only")
        self.assertTrue(result["untrusted_data"])
        self.assertTrue(result["candidates"])
        self.assertTrue(all("content" not in candidate for candidate in result["candidates"]))
        self.assertNotIn("Synthetic body", str(result))

    def test_missing_collector_is_reported_as_observation_degradation(self):
        self.assertTrue(self.composer.discover("alpha")["degraded"])
        plan = self.composer.compose("alpha")
        self.assertTrue(plan["degraded"])
        description = self.composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")
        self.assertTrue(description["degraded"])

    def test_discovery_silently_excludes_draft_unapproved_unsupported_license_and_provider(self):
        cases = [
            (dict(status="draft"), self.make_policy()),
            ({}, self.make_policy(approved_capabilities={})),
            ({"license": "UNLICENSED"}, self.make_policy()),
            ({"compatibility": {"codex": "untested"}}, self.make_policy()),
        ]
        for changes, policy in cases:
            with self.subTest(changes=changes):
                self.create("alpha", **changes)
                registry = self.registry_for()
                composer = CapabilityComposer(registry, policy_lookup=lambda p=policy: copy.deepcopy(p))
                result = composer.discover("alpha")
                self.assertEqual(result["candidates"], [])
                self.assertNotIn("skill.alpha", str(result))

    def test_provider_restriction_is_applied_when_manifest_declares_provider(self):
        self.policy.update(model_provider="provider-a", allowed_model_providers=[])
        self.reject(self.composer.compose, "alpha", budget=BASE_BUDGET)

    def test_compose_selects_stable_minimal_order_and_is_recommendation_only(self):
        plan = self.composer.compose("alpha shared", budget=BASE_BUDGET)
        self.assertEqual(plan["mode"], "recommendation_only")
        self.assertTrue(plan["untrusted_data"])
        self.assertEqual([item["id"] for item in plan["selected"]], ["skill.alpha"])
        self.assertEqual(plan["dependency_order"], ["skill.alpha"])
        self.assertNotIn("invoked", plan)
        self.assertNotIn("completed", plan)

    def test_exact_candidate_pool_and_stable_tie_breaking(self):
        one = self.composer.compose("shared", budget=BASE_BUDGET, candidate_ids=["skill.beta@0.1.0", "skill.alpha@0.1.0"])
        two = self.composer.compose("shared", budget=BASE_BUDGET, candidate_ids=["skill.alpha@0.1.0", "skill.beta@0.1.0"])
        self.assertEqual(one["selected"], two["selected"])
        self.assertEqual(one["selected"][0]["id"], "skill.alpha")
        self.reject(self.composer.compose, "alpha", budget=BASE_BUDGET, candidate_ids=["skill.alpha@9.9.9"])

    def test_no_match_and_budget_failure_have_explicit_fallback(self):
        no_match = self.composer.compose("unrelated phrase", budget=BASE_BUDGET)
        self.assertEqual(no_match["reason"], "no_match")
        low = self.composer.compose("alpha", budget=dict(BASE_BUDGET, max_skills=0))
        self.assertEqual(low["reason"], "budget_exceeded")
        self.assertEqual(low["selected"], [])
        self.assertIsNone(low["plan_id"])
        self.assertTrue(low["fallback"])

    def test_required_dependency_closure_and_total_count_budget(self):
        self.create("dep", triggers=["dep"])
        self.create("alpha", triggers=["alpha"], required_dependencies=["skill.dep@0.1.0"])
        registry = self.registry_for()
        composer = CapabilityComposer(registry, policy_lookup=lambda: self.make_policy())
        plan = composer.compose("alpha", budget=BASE_BUDGET)
        self.assertEqual(plan["dependency_order"], ["skill.dep", "skill.alpha"])
        limited = composer.compose("alpha", budget=dict(BASE_BUDGET, max_skills=1))
        self.assertEqual(limited["reason"], "budget_exceeded")

    def test_optional_dependency_requires_declared_exact_explicit_reference(self):
        self.create("extra", triggers=["extra"])
        self.create("alpha", triggers=["alpha"], optional_dependencies=["skill.extra@0.1.0"])
        registry = self.registry_for()
        composer = CapabilityComposer(registry, policy_lookup=lambda: self.make_policy())
        base = composer.compose("alpha", budget=BASE_BUDGET)
        self.assertEqual(base["dependency_order"], ["skill.alpha"])
        expanded = composer.compose("alpha", budget=BASE_BUDGET, optional_ids=["skill.extra@0.1.0"])
        self.assertEqual(set(expanded["dependency_order"]), {"skill.alpha", "skill.extra"})
        self.reject(composer.compose, "alpha", budget=BASE_BUDGET, optional_ids=["skill.extra@9.9.9"])

    def test_call_and_context_budgets_are_enforced(self):
        calls = self.composer.compose("alpha", budget=dict(BASE_BUDGET, max_calls=0))
        self.assertEqual(calls["reason"], "budget_exceeded")
        context = self.composer.compose("alpha", budget=dict(BASE_BUDGET, context_units=1))
        self.assertEqual(context["reason"], "budget_exceeded")

    def test_describe_only_returns_selected_exact_version_as_untrusted_data(self):
        plan = self.composer.compose("alpha", budget=BASE_BUDGET)
        described = self.composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")
        self.assertEqual(described["id"], "skill.alpha")
        self.assertTrue(described["untrusted_data"])
        self.assertIn("Synthetic body for alpha", described["content"])
        self.reject(self.composer.describe, plan["plan_id"], "skill.beta", "0.1.0")
        self.reject(self.composer.describe, plan["plan_id"], "skill.alpha", "9.9.9")

    def test_fake_plan_id_and_wrong_versions_are_rejected(self):
        self.reject(self.composer.describe, "not-a-plan", "skill.alpha", "0.1.0")

    def test_plan_expires_and_live_policy_epoch_change_invalidates_it(self):
        now = [100.0]
        composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy),
            clock=lambda: now[0], plan_ttl=5)
        plan = composer.compose("alpha", budget=BASE_BUDGET)
        now[0] += 6
        self.reject(composer.describe, plan["plan_id"], "skill.alpha", "0.1.0", code="CONFLICT")
        plan = composer.compose("alpha", budget=BASE_BUDGET)
        self.policy["access_epoch"] += 1
        self.reject(composer.describe, plan["plan_id"], "skill.alpha", "0.1.0")

    def test_revocation_and_source_drift_invalidate_describe(self):
        plan = self.composer.compose("alpha", budget=BASE_BUDGET)
        self.policy["approved_capabilities"] = {}
        self.reject(self.composer.describe, plan["plan_id"], "skill.alpha", "0.1.0")
        self.policy = self.make_policy()
        plan = self.composer.compose("alpha", budget=BASE_BUDGET)
        body = self.root / "alpha" / "SKILL.md"
        body.write_text(body.read_text(encoding="utf-8") + "changed", encoding="utf-8")
        self.reject(self.composer.describe, plan["plan_id"], "skill.alpha", "0.1.0", code="CONFLICT")

    def test_collector_policy_change_does_not_return_stale_body(self):
        plan = self.composer.compose("alpha", budget=BASE_BUDGET)
        def mutate_policy(event):
            if event["event_type"] == "capability.loaded":
                self.policy.update(approved_capabilities={})
        composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy),
            collector=mutate_policy)
        plan = composer.compose("alpha", budget=BASE_BUDGET)
        self.reject(composer.describe, plan["plan_id"], "skill.alpha", "0.1.0")

    def test_lazy_requests_degrade_to_recommendation_only(self):
        for mode in ("native_lazy", "proxy_lazy"):
            with self.subTest(mode=mode):
                result = self.composer.compose("alpha", budget=BASE_BUDGET, requested_mode=mode)
                self.assertEqual(result["mode"], "recommendation_only")
                self.assertTrue(result["limitations"])

    def test_no_execution_and_no_model_calls_are_reported(self):
        events = []
        composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy),
            collector=events.append)
        result = composer.compose("alpha", budget=BASE_BUDGET)
        serialized = str((result, events))
        self.assertNotIn("invoked", serialized)
        self.assertNotIn("completed", serialized)
        self.assertNotIn("model_call", serialized)
        self.assertNotIn("task_succeeded", serialized)

    def test_dependency_permission_and_approval_are_filtered_before_discovery(self):
        self.create("dep", permissions=dict(NONE, filesystem="write"))
        self.create("alpha", triggers=["alpha"], required_dependencies=["skill.dep@0.1.0"])
        composer = CapabilityComposer(self.registry_for(), policy_lookup=lambda: self.make_policy())
        self.assertEqual(composer.discover("alpha")["candidates"], [])
        self.assertEqual(composer.compose("alpha")["selected"], [])

    def test_invalid_policy_domain_budget_and_model_inputs_are_rejected(self):
        for policy in ({}, dict(self.policy, domain_id="another-domain"), dict(self.policy, access_epoch=True)):
            with self.subTest(policy=policy):
                composer = CapabilityComposer(self.registry, policy_lookup=lambda p=policy: p)
                self.reject(composer.discover, "alpha")
        for budget in ({}, dict(BASE_BUDGET, max_calls=True), dict(BASE_BUDGET, extra=1)):
            self.reject(self.composer.compose, "alpha", budget=budget)
        for value in ([], "", "x" * 1025):
            self.reject(self.composer.discover, value)
        self.reject(self.composer.compose, "alpha", requested_mode="execute")

    def test_missing_cycle_and_version_conflicts_are_registry_failures(self):
        self.create("alpha", required_dependencies=["skill.absent@0.1.0"])
        self.reject(self.registry_for, code="CONFLICT")
        self.create("alpha", required_dependencies=["skill.beta@0.2.0"])
        self.reject(self.registry_for, code="CONFLICT")
        self.create("alpha", required_dependencies=["skill.beta@0.1.0"])
        self.create("beta", required_dependencies=["skill.alpha@0.1.0"])
        self.reject(self.registry_for, code="CONFLICT")

    def test_unrelated_optional_cannot_be_smuggled_into_plan(self):
        self.reject(self.composer.compose, "alpha", optional_ids=["skill.beta@0.1.0"])

    def test_repeated_and_concurrent_describe_share_call_budget(self):
        plan = self.composer.compose("alpha", budget=dict(BASE_BUDGET, max_calls=3, context_units=64000))
        def read(_):
            try:
                self.composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")
                return True
            except KCEError as error:
                self.assertEqual(error.code, "BUDGET_EXCEEDED")
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(read, range(5))), 2)

    def test_actual_body_can_exceed_declaration_and_is_refused_at_describe(self):
        path = self.root / "alpha/SKILL.md"
        path.write_bytes(path.read_bytes() + b"x" * 10000)
        manifest_path = self.root / "alpha/capability.yaml"
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        manifest["content_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
        composer = CapabilityComposer(self.registry_for(), policy_lookup=lambda: copy.deepcopy(self.policy))
        plan = composer.compose("alpha")
        self.assertEqual(plan["reason"], "ok")
        self.reject(composer.describe, plan["plan_id"], "skill.alpha", "0.1.0", code="BUDGET_EXCEEDED")

    def test_budget_uses_feasible_cheaper_cover_when_greedy_winner_is_too_large(self):
        self.create("combo", triggers=["alpha", "beta"], cost=dict(instruction_tokens=3600, estimated_tool_calls=0))
        composer = CapabilityComposer(self.registry_for(), policy_lookup=lambda: self.make_policy())
        plan = composer.compose("alpha beta")
        self.assertEqual(plan["reason"], "ok")
        self.assertEqual(set(plan["dependency_order"]), {"skill.alpha", "skill.beta"})

    def test_collector_failures_degrade_but_policy_changes_fail_closed_on_all_outputs(self):
        def failing(event):
            raise RuntimeError("synthetic event sink unavailable")
        composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy), collector=failing)
        plan = composer.compose("alpha")
        self.assertTrue(plan["degraded"])
        self.assertTrue(composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")["degraded"])
        for method in ("discover", "compose"):
            self.policy = self.make_policy()
            def revoke(event):
                self.policy["access_epoch"] += 1
            composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy), collector=revoke)
            self.reject(getattr(composer, method), "alpha", code="CONFLICT")

    def test_costs_include_complete_plan_wire_and_loaded_response(self):
        plan = self.composer.compose("alpha")
        wire = len(json.dumps(plan, ensure_ascii=False, separators=(",", ":")).encode())
        self.assertGreaterEqual(plan["costs"]["overhead_units"], wire)
        response = self.composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")
        self.assertGreaterEqual(response["charged_units"], len(json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode()))

    def test_compose_does_not_return_plan_that_expired_in_collector(self):
        now = [100.0]
        def delay(event):
            now[0] += 10
        composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy),
            clock=lambda: now[0], plan_ttl=5, collector=delay)
        self.reject(composer.compose, "alpha", code="CONFLICT")

    def test_observatory_receives_only_scoped_unknown_attempts_without_task_or_body(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            store = EventStore(Path(directory), "synthetic-a", create=True)
            collector = EventCollector(store)
            composer = CapabilityComposer(self.registry, policy_lookup=lambda: copy.deepcopy(self.policy), collector=collector)
            composer.discover("alpha PRIVATE_QUERY_MARKER")
            plan = composer.compose("alpha PRIVATE_QUERY_MARKER")
            composer.describe(plan["plan_id"], "skill.alpha", "0.1.0")
            now = datetime.now(timezone.utc)
            events = store.read_events((now - timedelta(minutes=1)).isoformat(), (now + timedelta(minutes=1)).isoformat())
            self.assertEqual([item["event_type"] for item in events],
                ["capability.discovered", "capability.selected", "capability.loaded"])
            self.assertTrue(all(item["result_code"] == "unknown" for item in events))
            self.assertEqual(collector.dropped_count, 0)
            self.assertNotIn("PRIVATE_QUERY_MARKER", str(events))
            self.assertNotIn("Synthetic body", str(events))

    def test_returned_plan_changes_cannot_escalate_selected_versions(self):
        plan = self.composer.compose("alpha")
        plan["selected"].append(dict(id="skill.beta", version="0.1.0"))
        plan["dependency_order"].append("skill.beta")
        plan["costs"]["context_units"] = 0
        self.reject(self.composer.describe, plan["plan_id"], "skill.beta", "0.1.0", code="FORBIDDEN")

    def test_discovery_byte_limit_includes_degraded_field(self):
        for index in range(20):
            description = "x" * 512
            if index < 2:
                description = "中" * 512
            elif index == 2:
                description = "中" * 152 + "x" * 359 + "中"
            self.create("entry" + str(index), triggers=["common"], description=description)
        composer = CapabilityComposer(self.registry_for(), policy_lookup=lambda: self.make_policy())
        result = composer.discover("common", limit=20)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()), 16000)


if __name__ == "__main__":
    unittest.main()
