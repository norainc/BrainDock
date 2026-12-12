"""只读审计器使用合成锁结构；真实原生锁另在 live 脚本生成，不将此作为安装证据。"""
import hashlib
from pathlib import Path
import tempfile
import unittest

import yaml

from kce_core.adapters.apm import audit_apm_deployment
from kce_core.errors import KCEError

ROOT = Path(__file__).resolve().parents[1]


class APMAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.relative = ".agents/skills/demo/SKILL.md"
        path = self.root / self.relative
        path.parent.mkdir(parents=True)
        path.write_bytes(b"synthetic-only")
        self.expected = {self.relative: hashlib.sha256(path.read_bytes()).hexdigest()}
        self.lock = dict(lockfile_version="4", apm_version="0.39.1", manifest_targets=["codex"],
            dependencies=[dict(source="local", local_path="synthetic-source", deployed_files=[".agents/skills/demo", self.relative],
                deployed_file_hashes={self.relative: "sha256:" + self.expected[self.relative]})],
            deployments=[dict(kind="project-relative", target="codex", value=name, runtime=None, scope="project",
                owners=["synthetic-source"], active_owner="synthetic-source",
                content_hash="sha256:" + self.expected[name] if name in self.expected else None)
                for name in (".agents/skills/demo", self.relative)])

    def audit(self):
        path = self.root / "apm.lock.yaml"
        path.write_text(yaml.safe_dump(self.lock), encoding="utf-8")
        return audit_apm_deployment(self.root, expected_lock_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), expected_files=self.expected)

    def test_unknown_native_version_and_missing_hash(self):
        for key, value in (("lockfile_version", "3"), ("apm_version", "0.39.2")):
            original = self.lock[key]
            self.lock[key] = value
            with self.assertRaises(KCEError):
                self.audit()
            self.lock[key] = original
        self.lock["dependencies"][0]["deployed_file_hashes"] = {}
        with self.assertRaises(KCEError):
            self.audit()

    def test_path_escape_and_unowned_file(self):
        for name in ("../outside", "AGENTS.md", ".claude/settings.json", ".agents/skills/demo/../../outside"):
            self.expected = {name: "0" * 64}
            self.lock["dependencies"][0]["deployed_file_hashes"] = {name: "sha256:" + "0" * 64}
            with self.assertRaises(KCEError):
                self.audit()

    def test_deployed_drift_missing_and_extra_resource(self):
        path = self.root / self.relative
        path.write_bytes(b"MANUAL_EDIT")
        with self.assertRaises(KCEError):
            self.audit()
        path.write_bytes(b"synthetic-only")
        (path.parent / "unexpected.md").write_bytes(b"INJECTED_RESOURCE")
        with self.assertRaises(KCEError):
            self.audit()

    def test_lock_drift_and_expected_files_cannot_omit_target(self):
        self.audit()
        with self.assertRaises(KCEError):
            audit_apm_deployment(self.root, expected_lock_sha256="0" * 64, expected_files=self.expected)
        self.lock["dependencies"][0]["deployed_file_hashes"][".claude/skills/demo/SKILL.md"] = "sha256:" + "1" * 64
        with self.assertRaises(KCEError):
            self.audit()

    def test_success_is_readonly_and_reports_exact_file_set(self):
        result = self.audit()
        self.assertEqual(result["verified_files"], self.expected)
        self.assertEqual(result["apm_version"], "0.39.1")

    def test_unhashed_deployment_rows_and_mismatched_targets_refused(self):
        self.lock["dependencies"][0]["deployed_files"].append(".claude/settings.json")
        with self.assertRaises(KCEError):
            self.audit()
        self.lock["dependencies"][0]["deployed_files"].pop()
        self.lock["deployments"].append(dict(kind="project-relative", target="claude", value=".claude/settings.json", content_hash=None))
        with self.assertRaises(KCEError):
            self.audit()
        self.lock["deployments"].pop()
        self.lock["deployments"][1]["target"] = "claude"
        with self.assertRaises(KCEError):
            self.audit()

    def test_hidden_git_resource_cannot_bypass_drift(self):
        hidden = self.root / ".agents/skills/demo/.git"
        hidden.mkdir()
        (hidden / "injected.md").write_bytes(b"HIDDEN_INJECTED")
        with self.assertRaises(KCEError):
            self.audit()

    def test_unverified_native_branches_and_unknown_fields_refused(self):
        for key in ("local_deployed_files", "local_staged_files", "mcp_servers", "lsp_servers", "replacements", "unknown"):
            with self.subTest(key=key):
                self.lock[key] = [".claude/settings.json"]
                with self.assertRaises(KCEError):
                    self.audit()
                self.lock.pop(key)
        self.lock["dependencies"][0]["unverified_executable"] = "some-command"
        with self.assertRaises(KCEError):
            self.audit()


if __name__ == "__main__":
    unittest.main()
