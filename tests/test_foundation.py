"""KCE-004：只使用临时目录与合成知识，测试策略拒绝和只读行为。"""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

from kce_core.errors import KCEError
from kce_core.validation import (validate_knowledge, validate_agent_draft,
                                 validate_publication, validate_knowledge_files)
from kce_core.deployment import load_deployment, resolve_within, validate_isolation

ROOT = Path(__file__).resolve().parents[1]


def note():
    return dict(id="KB-TEST-001", title="合成测试", type="concept", domain="demo",
                topics=[], scope="personal", sensitivity="private", status="draft",
                confidence="unverified", revision=1, created_at="2026-11-30",
                updated_at="2026-11-30", summary="合成摘要", sources=["SRC-DEMO"],
                related=[], project_refs=[])


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def reject(self, function, *args, code="INVALID_ARGUMENT", **kwargs):
        with self.assertRaises(KCEError) as result:
            function(*args, **kwargs)
        self.assertEqual(result.exception.code, code)

    def config(self, directory=None, **changes):
        directory = directory or self.base
        directory.mkdir(parents=True, exist_ok=True)
        data = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        data.update(changes)
        path = directory / "deployment.yaml"
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        return path

    def markdown(self, name, metadata):
        path = self.base / name
        path.write_text("---\n" + yaml.safe_dump(metadata) + "---\n# 合成正文\n", encoding="utf-8")
        return path

    def test_invalid_metadata(self):
        for change in ({"revision": True}, {"revision": 1.0}, {"revision": 0},
                       {"created_at": "2026-02-30"}, {"role": "admin"},
                       {"permalink": 2}, {"embed": "false"}, {"status": "published"}):
            with self.subTest(change=change):
                self.reject(validate_knowledge, note() | change)

    def test_canonical_without_mutation(self):
        original = note() | {"permalink": "demo/test", "embed": False}
        saved = copy.deepcopy(original)
        canonical = validate_knowledge(original)
        self.assertEqual(canonical, note())
        canonical["sources"].append("MUTATED")
        self.assertEqual(original, saved)

    def test_draft_and_publication_boundaries(self):
        self.reject(validate_agent_draft, note() | {"status": "verified"}, code="FORBIDDEN")
        self.reject(validate_agent_draft, note() | {"sources": []})
        self.reject(validate_publication, note(), actor="contributor", reviewer_id="human", code="FORBIDDEN")
        self.reject(validate_publication, note(), actor="reviewer", reviewer_id=" ")
        self.reject(validate_publication, note() | {"sources": []}, actor="admin", reviewer_id="human")
        self.assertEqual(validate_agent_draft(note()), note())
        self.assertEqual(validate_publication(note(), actor="reviewer", reviewer_id="human"), note())

    def test_duplicate_ids_and_no_rewrite(self):
        first = self.markdown("a.md", note())
        second = self.markdown("b.md", note())
        before = first.read_bytes()
        self.reject(validate_knowledge_files, [first, second], code="CONFLICT")
        self.assertEqual(validate_knowledge_files([first]), [note()])
        self.assertEqual(first.read_bytes(), before)

    def test_duplicate_yaml_key_rejected(self):
        path = self.config()
        path.write_text(path.read_text(encoding="utf-8") + "domain_id: other\n", encoding="utf-8")
        self.reject(load_deployment, path)
        path = self.markdown("duplicate.md", note())
        path.write_text(path.read_text(encoding="utf-8").replace("id: KB-TEST-001", "id: KB-TEST-001\nid: second"), encoding="utf-8")
        self.reject(validate_knowledge_files, [path])

    def test_path_traversal_and_windows_forms(self):
        for value in ("../escape", "/absolute", "C:\\escape", "C:relative", "\\\\host\\share", "x:stream", "a\x00b", "a/../b"):
            with self.subTest(value=value):
                self.reject(resolve_within, self.base, value, code="FORBIDDEN")
        self.assertEqual(resolve_within(self.base, "a/b.md"), self.base / "a/b.md")

    def test_link_escape(self):
        outside = self.base.parent / (self.base.name + "-outside")
        outside.mkdir()
        self.addCleanup(outside.rmdir)
        link = self.base / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(link.rmdir if os.name == "nt" else link.unlink)
        self.reject(resolve_within, self.base, "linked/file.md", code="FORBIDDEN")

    def test_windows_ambiguous_components(self):
        for value in (".. /file", "folder./file", "CON", "dir/NUL.txt", "x?/file", "file ",
                      "aux .md", "a/ConIn$.txt", "conout$", "folder/com¹.md",
                      "folder/LPT³.txt", "dir\\lpt9.txt"):
            with self.subTest(value=value):
                self.reject(resolve_within, self.base, value, code="FORBIDDEN")
        for value in ("console.md", "com10.md", "lpt0.txt", ".config/notes.md"):
            with self.subTest(value=value):
                self.assertEqual(resolve_within(self.base, value), self.base / value)

    def test_existing_file_cannot_be_deployment_root(self):
        (self.base / "knowledge").write_text("synthetic", encoding="utf-8")
        self.reject(load_deployment, self.config())
        self.reject(load_deployment, self.config(knowledge_root="knowledge/child"))

    def test_bad_deployments(self):
        for changes in ({"knowledge_root": "../outside"}, {"runtime_root": "./knowledge/sub"},
                        {"extra": True}, {"network": {"default_deny": False}},
                        {"review": {"agent_write_mode": "all", "publish_requires_human": True}},
                        {"composer": {"mode": "proxy"}}):
            with self.subTest(changes=changes):
                self.reject(load_deployment, self.config(**changes),
                            code="FORBIDDEN" if "knowledge_root" in changes else "INVALID_ARGUMENT")

    def test_default_provider_denied_and_explicit_allowlist(self):
        deployment = load_deployment(self.config())
        self.reject(deployment.assert_provider_allowed, "demo-provider", code="FORBIDDEN")
        path = self.config(network={"default_deny": True, "allowed_model_providers": ["demo-provider"]})
        load_deployment(path).assert_provider_allowed("demo-provider")

    def test_domain_isolation(self):
        first = load_deployment(self.config(self.base / "one"))
        second = load_deployment(self.config(self.base / "two", domain_id="second"))
        validate_isolation([first, second])
        self.reject(validate_isolation, [first, first], code="FORBIDDEN")
        nested = load_deployment(self.config(self.base / "one/nested", domain_id="third"))
        self.reject(validate_isolation, [first, nested], code="FORBIDDEN")

    def test_cli_json_exit_and_read_only(self):
        config = self.config()
        document = self.markdown("note.md", note())
        duplicate = self.markdown("duplicate.md", note())
        forbidden = self.config(self.base / "forbidden", knowledge_root="../outside")
        before = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        for arguments, exit_code in ((["doctor", "--config", str(config)], 0),
                                     (["kb", "validate", "--file", str(document)], 0),
                                     (["kb", "validate"], 2),
                                     (["doctor", "--config", str(forbidden)], 3),
                                     (["kb", "validate", "--file", str(document), "--file", str(duplicate)], 4),
                                     (["doctor", "--config", str(self.base / "missing")], 5)):
            result = subprocess.run([sys.executable, "-m", "kce_core", *arguments],
                                    capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, exit_code, result.stderr)
            response = json.loads(result.stdout)
            self.assertEqual(response["ok"], exit_code == 0)
            self.assertTrue(response["request_id"])
            self.assertNotIn("SRC-DEMO", result.stdout)
        after = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_cli_errors_without_utf8_console(self):
        environment = os.environ.copy()
        environment.update(PYTHONUTF8="0", PYTHONIOENCODING="ascii")
        result = subprocess.run([sys.executable, "-m", "kce_core", "kb", "validate"],
                                capture_output=True, env=environment)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout.decode("utf-8"))["error"]["code"], "INVALID_ARGUMENT")

    def test_malformed_yaml_returns_json_error(self):
        path = self.base / "malformed.yaml"
        for payload in ("[" * 1100 + "0" + "]" * 1100, "x: " + "9" * 5000):
            with self.subTest(length=len(payload)):
                path.write_text(payload, encoding="utf-8")
                result = subprocess.run([sys.executable, "-m", "kce_core", "doctor", "--config", str(path)],
                                        capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 2, result.stderr[-500:])
                self.assertEqual(json.loads(result.stdout)["error"]["code"], "INVALID_ARGUMENT")
                self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
