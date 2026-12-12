"""历史准备源码只按实际ZIP字节核证，不能拿当前版本冒充或跳过冻结。"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs/evidence"))
import kce014_full_authority_import as importer


class FullImportEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "packages").mkdir()
        (self.root / "docs/evidence").mkdir(parents=True)
        self.source = self.root / "packages/fixture.py"
        self.source.write_bytes(b"original synthetic source")
        expected = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.verified = dict(source_sha256={"packages/fixture.py": expected})
        self.archive = self.root / "docs/evidence/input.zip"
        with zipfile.ZipFile(self.archive, "x") as archive:
            archive.writestr("packages/fixture.py", self.source.read_bytes())
        self.manifest = self.root / "docs/evidence/KCE-014-full-baseline-input-test.json"
        self.manifest.write_text(json.dumps(dict(archive="input.zip", files=self.verified["source_sha256"],
            source_sha=hashlib.sha256(self.archive.read_bytes()).hexdigest())), encoding="utf-8")
        self.patch = patch.object(importer, "ROOT", self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_current_source_needs_no_historical_claim(self):
        value = importer.check_preparation_revision(self.verified)
        self.assertEqual(value["historical_preparation_files"], [])

    def test_changed_source_without_explicit_archive_refuses(self):
        self.source.write_bytes(b"new reader")
        with self.assertRaises(AssertionError):
            importer.check_preparation_revision(self.verified)

    def test_changed_source_is_proven_by_zip_without_executing_or_replacing_it(self):
        self.source.write_bytes(b"new reader")
        value = importer.check_preparation_revision(self.verified, self.manifest)
        self.assertEqual(value["historical_preparation_files"], ["packages/fixture.py"])
        self.assertEqual(self.source.read_bytes(), b"new reader")

    def test_corrupt_archive_or_escaping_source_refuses(self):
        self.archive.write_bytes(self.archive.read_bytes()+b"CORRUPTION")
        with self.assertRaises(AssertionError):
            importer.check_preparation_revision(self.verified, self.manifest)
        with self.assertRaises(AssertionError):
            importer.check_preparation_revision(dict(source_sha256={"../outside": "0"*64}))

    def test_duplicate_zip_names_are_not_an_ambiguous_source_proof(self):
        self.source.write_bytes(b"new reader")
        with self.assertWarns(UserWarning):
            with zipfile.ZipFile(self.archive, "a") as archive:
                archive.writestr("packages/fixture.py", b"original synthetic source")
        value = json.loads(self.manifest.read_bytes())
        value["source_sha"] = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(AssertionError):
            importer.check_preparation_revision(self.verified, self.manifest)


if __name__ == "__main__":
    unittest.main()
