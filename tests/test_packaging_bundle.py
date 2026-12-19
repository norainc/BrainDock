"""验证 wheel 内置只读资源副本与仓库权威源逐字节一致，防止发包漂移。"""
import hashlib
from pathlib import Path
import unittest

from kce_core._compat import resource_path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_ROOT = ROOT / "packages" / "kce_core" / "_data"


class PackagingBundleTests(unittest.TestCase):
    def test_bundled_data_matches_repo_sources_byte_for_byte(self):
        expected_pairs = [
            *(("specs/" + p.name, p) for p in sorted((ROOT / "specs").glob("*.json"))),
            *(("migrations/" + p.name, p) for p in sorted((ROOT / "migrations").glob("*.sql"))),
            *(("examples/skills/" + p.name, p) for p in sorted((ROOT / "examples/skills").glob("braindock-*.md"))),
        ]
        self.assertGreaterEqual(len(expected_pairs), 14)
        for rel, src in expected_pairs:
            bundled = BUNDLE_ROOT / rel
            self.assertTrue(bundled.is_file(), f"missing bundled resource: {rel}")
            self.assertEqual(
                hashlib.sha256(bundled.read_bytes()).hexdigest(),
                hashlib.sha256(src.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
                f"bundled resource drifted: {rel}",
            )
            self.assertTrue(resource_path(rel).is_file())


if __name__ == "__main__":
    unittest.main()
