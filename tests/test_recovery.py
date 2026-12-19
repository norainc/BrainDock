"""合成恢复夹具；原数据不覆盖，批准收据不自动重新生效。"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kce_core.errors import KCEError
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.recovery import create_snapshot, restore_snapshot

ROOT = Path(__file__).resolve().parents[1]


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.vault, self.cap, self.runtime = [self.base / name for name in ("vault", "cap", "runtime")]
        for path in (self.vault / "wiki", self.cap, self.runtime):
            path.mkdir(parents=True)
        self.authority = PublicationAuthority.bootstrap(self.vault, "demo")
        (self.vault / "wiki/note.md").write_bytes(b"synthetic\r\n")
        (self.cap / "SKILL.md").write_bytes(b"synthetic skill\n")
        self.store = EventStore(self.runtime, "demo", create=True)

    def snapshot(self):
        return create_snapshot(self.store, "snapshots/one", knowledge_root=self.vault,
                               capability_root=self.cap, knowledge_files=["wiki/note.md"],
                               capability_files=["SKILL.md"])

    def restore(self, snapshot, **changes):
        return restore_snapshot(self.runtime / "snapshots/one", self.base / "restored",
                                domain_id=changes.get("domain_id", "demo"),
                                manifest_sha256=changes.get("manifest_sha256", snapshot["manifest_sha256"]))

    def reject(self, code, function, *args, **kwargs):
        with self.assertRaises(KCEError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_tampered_payload_rejected_before_destination_creation(self):
        snapshot = self.snapshot()
        (self.runtime / "snapshots/one/knowledge/wiki/note.md").write_bytes(b"tampered")
        self.reject("CONFLICT", self.restore, snapshot)
        self.assertFalse((self.base / "restored").exists())

    def test_manifest_needs_external_trusted_digest(self):
        snapshot = self.snapshot()
        self.reject("CONFLICT", self.restore, snapshot, manifest_sha256="0" * 64)

    def test_cross_domain_restore_refused(self):
        snapshot = self.snapshot()
        self.reject("FORBIDDEN", self.restore, snapshot, domain_id="company")

    def test_missing_and_extra_files_refused(self):
        snapshot = self.snapshot()
        extra = self.runtime / "snapshots/one/extra.txt"
        extra.write_bytes(b"extra")
        self.reject("CONFLICT", self.restore, snapshot)
        extra.unlink()  # 仅销毁该测试刚创建的额外文件。
        (self.runtime / "snapshots/one/knowledge/wiki/note.md").unlink()
        self.reject("CONFLICT", self.restore, snapshot)

    def test_restore_never_overwrites_existing_directory(self):
        snapshot = self.snapshot()
        (self.base / "restored").mkdir()
        marker = self.base / "restored/marker"
        marker.write_bytes(b"keep")
        self.reject("CONFLICT", self.restore, snapshot)
        self.assertEqual(marker.read_bytes(), b"keep")

    def test_source_selection_rejects_escape_and_control_injection(self):
        for relative in ("../outside.md", ".knowledge/publications.json", ".git/config", "wiki/CON.md"):
            with self.subTest(relative=relative):
                self.reject("FORBIDDEN", create_snapshot, self.store, "snapshots/bad", knowledge_root=self.vault,
                            capability_root=self.cap, knowledge_files=[relative], capability_files=["SKILL.md"])

    def test_snapshot_never_overwrites_existing_bundle(self):
        self.snapshot()
        self.reject("CONFLICT", self.snapshot)

    def test_restore_keeps_approval_receipts_inert_and_hashes_separate(self):
        snapshot = self.snapshot()
        original = (self.vault / ".knowledge/publications.json").read_bytes()
        result = self.restore(snapshot)
        restored = self.base / "restored"
        self.assertEqual(result["state"], "quarantined")
        self.assertFalse((restored / "knowledge/.knowledge").exists())
        self.assertEqual((restored / "audit/.knowledge/publications.json").read_bytes(), original)
        self.reject("UNAVAILABLE", PublicationAuthority, restored / "knowledge", "demo")
        self.assertEqual((self.vault / ".knowledge/publications.json").read_bytes(), original)
        self.assertEqual((restored / "knowledge/wiki/note.md").read_bytes(), b"synthetic\r\n")
        manifest = json.loads((self.runtime / "snapshots/one/manifest.json").read_text(encoding="utf-8"))
        item = manifest["files"]["knowledge/wiki/note.md"]
        self.assertNotEqual(item["sha256"], item["canonical_lf_sha256"])
        self.assertIsNone(manifest["git_revision"])
        self.assertEqual(result["event_integrity"], "ok")

    def test_bad_event_db_is_not_a_successful_snapshot(self):
        self.store.path.write_bytes(b"bad sqlite")
        self.reject("UNAVAILABLE", self.snapshot)
        self.assertFalse((self.runtime / "snapshots/one/manifest.json").exists())

    def test_source_change_during_backup_leaves_no_manifest(self):
        backup = self.store.backup
        def changed(relative):
            result = backup(relative)
            (self.vault / "wiki/note.md").write_bytes(b"changed")
            return result
        with patch.object(self.store, "backup", side_effect=changed):
            self.reject("CONFLICT", self.snapshot)
        self.assertFalse((self.runtime / "snapshots/one/manifest.json").exists())

    def test_restore_write_failure_never_marks_success(self):
        snapshot = self.snapshot()
        with patch("kce_core.recovery.write_new", side_effect=OSError("synthetic")):
            self.reject("UNAVAILABLE", self.restore, snapshot)
        self.assertFalse((self.base / "restored/recovery.json").exists())

    def test_bad_database_with_matching_manifest_hash_is_rejected(self):
        snapshot = self.snapshot()
        base = self.runtime / "snapshots/one"
        (base / "events/observatory.sqlite3").write_bytes(b"bad")
        manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"]["events/observatory.sqlite3"] = dict(size=3, sha256=hashlib.sha256(b"bad").hexdigest())
        raw = json.dumps(manifest).encode()
        (base / "manifest.json").write_bytes(raw)
        self.reject("UNAVAILABLE", self.restore, snapshot, manifest_sha256=hashlib.sha256(raw).hexdigest())

    def test_symlink_source_refused(self):
        link = self.vault / "wiki/link.md"
        try:
            link.symlink_to(self.cap / "SKILL.md")
        except OSError:
            # Windows无symlink权限时使用系统支持的目录junction，仍在本夹具内。
            import subprocess
            link = self.vault / "wiki/linked"
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.cap)], capture_output=True)
            self.assertEqual(result.returncode, 0)
            relative = "wiki/linked/SKILL.md"
        else:
            relative = "wiki/link.md"
        self.reject("FORBIDDEN", create_snapshot, self.store, "snapshots/link", knowledge_root=self.vault,
                    capability_root=self.cap, knowledge_files=[relative], capability_files=["SKILL.md"])

    def test_extra_file_appearing_during_restore_is_rejected(self):
        snapshot = self.snapshot()
        from kce_core.recovery import write_new
        def changed(path, raw, **kwargs):
            write_new(path, raw, **kwargs)
            (self.runtime / "snapshots/one/extra.txt").write_bytes(b"extra")
        with patch("kce_core.recovery.write_new", side_effect=changed):
            self.reject("CONFLICT", self.restore, snapshot)
        self.assertFalse((self.base / "restored/recovery.json").exists())

    def test_destination_tampering_before_success_is_rejected(self):
        snapshot = self.snapshot()
        from kce_core.recovery import write_new
        def changed(path, raw, **kwargs):
            write_new(path, raw, **kwargs)
            if path.name == "note.md":
                path.write_bytes(b"changed destination")
        with patch("kce_core.recovery.write_new", side_effect=changed):
            self.reject("CONFLICT", self.restore, snapshot)
        self.assertFalse((self.base / "restored/recovery.json").exists())

    def test_snapshot_budget_stops_before_reading_all_sources(self):
        from kce_core.recovery import _read
        reads = []
        def tracked(path):
            reads.append(path)
            return _read(path)
        with patch("kce_core.recovery.TOTAL_LIMIT", 8 * 1024 * 1024 + 1), patch("kce_core.recovery._read", side_effect=tracked):
            self.reject("BUDGET_EXCEEDED", self.snapshot)
        self.assertEqual(len(reads), 1)

    def test_root_alias_cannot_hide_nested_sources(self):
        (self.base / "alias-parent").mkdir()
        nested = self.vault / "nested-cap"
        nested.mkdir()
        (nested / "SKILL.md").write_bytes(b"nested")
        alias = self.base / "alias-parent/../vault/nested-cap"
        self.reject("FORBIDDEN", create_snapshot, self.store, "snapshots/alias", knowledge_root=self.vault,
                    capability_root=alias, knowledge_files=["wiki/note.md"], capability_files=["SKILL.md"])


if __name__ == "__main__":
    unittest.main()
