"""固定合成能力快照；先验证拒绝、漂移与权限，不执行技能。"""
import copy
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

from kce_core.capabilities import capability_snapshot, build_registry
from kce_core.errors import KCEError


ROOT = Path(__file__).resolve().parents[1]
NONE = dict(filesystem="none", network=False, database="none")


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.create("alpha")

    def create(self, directory_name, **changes):
        name = directory_name
        directory = self.root / name
        directory.mkdir(exist_ok=True)
        skill = directory / "SKILL.md"
        skill.write_text(f"---\nname: {name}\nversion: '{changes.get('version', '0.1.0')}'\ndescription: Synthetic only\n---\nReturn synthetic review.\n", encoding="utf-8")
        manifest = dict(id="skill." + name, name=name, version="0.1.0", kind="skill", domain="demo",
            status="stable", description="Synthetic only", triggers=[name], inputs=["fixture"], outputs=["report"],
            knowledge_refs=[], required_dependencies=[], optional_dependencies=[], permissions=copy.deepcopy(NONE),
            cost=dict(instruction_tokens=50, estimated_tool_calls=0), compatibility=dict(codex="untested"),
            source_ref="local-authored-synthetic:test", license="MIT", resources={},
            content_sha256=hashlib.sha256(skill.read_bytes()).hexdigest())
        manifest.update(changes)
        self.save(name, manifest)
        return manifest

    def save(self, name, manifest):
        (self.root / name / "capability.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    def registry(self, expected=None):
        return build_registry(self.root, domain_id="synthetic-a", expected_snapshot=expected or capability_snapshot(self.root))

    def reject(self, function, *args, code="INVALID_ARGUMENT", **kwargs):
        with self.assertRaises(KCEError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_unknown_fields_missing_provenance_and_semver(self):
        for changes in ({"extra": "x"}, {"source_ref": ""}, {"license": ""}, {"content_sha256": "bad"},
                        {"version": "01.0.0"}, {"required_dependencies": ["skill.alpha@^0.1.0"]}):
            with self.subTest(changes=changes):
                self.create("alpha", **changes)
                self.reject(self.registry)

    def test_duplicate_id_and_yaml_keys(self):
        self.create("beta", id="skill.alpha")
        self.reject(self.registry, code="CONFLICT")
        path = self.root / "beta/capability.yaml"
        self.create("beta")
        path.write_text(path.read_text(encoding="utf-8") + "id: skill.injected\n", encoding="utf-8")
        self.reject(self.registry)

    def test_missing_conflicting_and_cycle_dependencies(self):
        self.create("alpha", required_dependencies=["skill.missing@0.1.0"])
        self.reject(self.registry, code="CONFLICT")
        self.create("beta")
        self.create("alpha", required_dependencies=["skill.beta@0.2.0"])
        self.reject(self.registry, code="CONFLICT")
        self.create("alpha", required_dependencies=["skill.beta@0.1.0"])
        self.create("beta", required_dependencies=["skill.alpha@0.1.0"])
        self.reject(self.registry, code="CONFLICT")

    def test_optional_absence_allowed_but_present_conflict_rejected(self):
        self.create("alpha", optional_dependencies=["skill.beta@0.1.0"])
        self.assertEqual(len(self.registry().catalog()["capabilities"]), 1)
        self.create("beta", version="0.2.0")
        self.reject(self.registry, code="CONFLICT")

    def test_optional_dependency_not_implicitly_loaded(self):
        self.create("beta", status="draft", permissions=dict(filesystem="write", network=True, database="write"))
        self.create("alpha", optional_dependencies=["skill.beta@0.1.0"])
        result = self.registry().read_skill("skill.alpha", "0.1.0", allowed_permissions=NONE)
        self.assertEqual(result["id"], "skill.alpha")

    def test_snapshot_requires_exact_content_and_rechecks_every_output(self):
        expected = capability_snapshot(self.root)
        registry = self.registry(expected)
        path = self.root / "alpha/SKILL.md"
        path.write_text(path.read_text(encoding="utf-8") + "MUTATED", encoding="utf-8")
        self.reject(self.registry, expected, code="CONFLICT")
        self.reject(registry.catalog, code="CONFLICT")
        self.reject(registry.read_skill, "skill.alpha", "0.1.0", allowed_permissions=NONE, code="CONFLICT")

    def test_body_resource_and_frontmatter_mismatch(self):
        self.create("alpha", content_sha256="0" * 64)
        self.reject(self.registry, code="CONFLICT")
        self.create("alpha", name="different")
        self.reject(self.registry, code="CONFLICT")
        self.create("alpha", resources={"../outside": "0" * 64})
        self.reject(self.registry, code="FORBIDDEN")
        self.create("alpha", resources={"reference.md": "0" * 64})
        self.reject(self.registry, code="UNAVAILABLE")
        (self.root / "alpha/reference.md").write_text("reference", encoding="utf-8")
        self.reject(self.registry, code="CONFLICT")

    def test_permission_and_dependency_permissions_cannot_be_escalated(self):
        self.create("beta", permissions=dict(filesystem="write", network=False, database="none"))
        self.create("alpha", required_dependencies=["skill.beta@0.1.0"])
        registry = self.registry()
        self.reject(registry.read_skill, "skill.alpha", "0.1.0", allowed_permissions=NONE, code="FORBIDDEN")
        for invalid in ({}, dict(filesystem="all", network=False, database="none"), NONE | {"network": 0}):
            self.reject(registry.read_skill, "skill.alpha", "0.1.0", allowed_permissions=invalid)

    def test_draft_and_unknown_versions_refused(self):
        self.create("alpha", status="draft")
        registry = self.registry()
        self.reject(registry.read_skill, "skill.alpha", "0.1.0", allowed_permissions=NONE, code="APPROVAL_REQUIRED")
        self.reject(registry.read_skill, "skill.alpha", "0.2.0", allowed_permissions=NONE, code="NOT_FOUND")

    def test_invalid_read_identifiers_are_structured_errors(self):
        registry = self.registry()
        for identifier, version in (([], "0.1.0"), ("skill.alpha", []), ("", "0.1.0")):
            self.reject(registry.read_skill, identifier, version, allowed_permissions=NONE)

    def test_light_catalog_copies_and_pinned_read(self):
        self.create("beta")
        self.create("alpha", required_dependencies=["skill.beta@0.1.0"])
        registry = self.registry()
        catalog = registry.catalog()
        self.assertEqual(catalog["source_kind"], "content-snapshot-not-git-commit")
        self.assertNotIn("Return synthetic review", str(catalog))
        catalog["capabilities"][0]["permissions"]["network"] = True
        self.assertFalse(registry.catalog()["capabilities"][0]["permissions"]["network"])
        result = registry.read_skill("skill.alpha", "0.1.0", allowed_permissions=NONE)
        self.assertIn("Return synthetic review", result["content"])
        self.assertEqual(result["content_sha256"], hashlib.sha256(result["content"].encode()).hexdigest())

    def test_empty_root_and_link_refused(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.reject(build_registry, empty, domain_id="synthetic-a", expected_snapshot=capability_snapshot(empty))
        link = self.root / "linked"
        if os.name == "nt":
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.root / "alpha")], capture_output=True)
            self.assertEqual(result.returncode, 0)
        else:
            link.symlink_to(self.root / "alpha", target_is_directory=True)
        self.reject(capability_snapshot, self.root, code="FORBIDDEN")

    def test_declared_resource_and_manifest_drift(self):
        path = self.root / "alpha/reference.md"
        path.write_bytes(b"SYNTHETIC_REFERENCE")
        manifest = self.create("alpha", resources={"reference.md": hashlib.sha256(path.read_bytes()).hexdigest()})
        registry = self.registry()
        self.assertIn("content", registry.read_skill("skill.alpha", "0.1.0", allowed_permissions=NONE))
        manifest["permissions"]["network"] = True
        self.save("alpha", manifest)
        self.reject(registry.catalog, code="CONFLICT")
        registry = self.registry()
        path.write_bytes(b"ALTERED_RESOURCE")
        self.reject(registry.catalog, code="CONFLICT")
        self.reject(self.registry, code="CONFLICT")

    def test_example_manifests_remain_draft_and_unexecutable(self):
        root = ROOT / "examples/skills"
        registry = build_registry(root, domain_id="synthetic-examples", expected_snapshot=capability_snapshot(root))
        catalog = registry.catalog()["capabilities"]
        self.assertEqual(len(catalog), 5)
        for manifest in catalog:
            self.assertEqual(manifest["status"], "draft")
            self.reject(registry.read_skill, manifest["id"], manifest["version"], allowed_permissions=NONE, code="APPROVAL_REQUIRED")


if __name__ == "__main__":
    unittest.main()
