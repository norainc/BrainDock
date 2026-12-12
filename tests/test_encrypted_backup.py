"""标准AEAD封存的负向契约；密钥仅在独立临时合成路径。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from kce_core.errors import KCEError
from kce_core.encrypted_backup import seal_files, unseal_files

ROOT = Path(__file__).resolve().parents[1]


class EncryptedBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        for name in ("sources", "keys", "backup"):
            (self.base / name).mkdir()
        self.key = self.base / "keys/key.bin"
        self.key.write_bytes(AESGCM.generate_key(bit_length=256))
        self.key.chmod(0o600)
        self.note = self.base / "sources/note.md"
        self.note.write_bytes(b"SYNTHETIC_PRIVATE_BACKUP_BODY")
        self.target = self.base / "backup/archive.kceb"

    def seal(self, **changes):
        return seal_files(changes.get("files", {"snapshot/note.md": self.note}), self.target,
                          key_file=changes.get("key_file", self.key), domain_id="demo")

    def unseal(self, **changes):
        return unseal_files(self.target, self.base / "restored", key_file=changes.get("key_file", self.key),
                            domain_id=changes.get("domain_id", "demo"))

    def reject(self, code, function, *args, **kwargs):
        with self.assertRaises(KCEError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_missing_key_creates_no_plaintext(self):
        self.seal()
        self.reject("UNAVAILABLE", self.unseal, key_file=self.base / "keys/missing")
        self.assertFalse((self.base / "restored").exists())

    def test_wrong_key_and_domain_fail_authentication(self):
        self.seal()
        wrong = self.base / "keys/wrong.bin"
        wrong.write_bytes(AESGCM.generate_key(bit_length=256)); wrong.chmod(0o600)
        self.reject("FORBIDDEN", self.unseal, key_file=wrong)
        self.reject("FORBIDDEN", self.unseal, domain_id="company")
        self.assertFalse((self.base / "restored").exists())

    def test_tampered_ciphertext_rejected_before_plaintext(self):
        self.seal()
        raw = bytearray(self.target.read_bytes()); raw[-1] ^= 1; self.target.write_bytes(raw)
        self.reject("FORBIDDEN", self.unseal)
        self.assertFalse((self.base / "restored").exists())

    def test_short_or_bad_key_refused(self):
        self.key.write_bytes(b"bad")
        self.reject("INVALID_ARGUMENT", self.seal)
        self.assertFalse(self.target.exists())

    def test_key_may_not_be_in_input_tree_or_backup_tree(self):
        self.reject("FORBIDDEN", self.seal, files={"snapshot/key.bin": self.key})
        nested = self.base / "sources/key.bin"
        nested.write_bytes(self.key.read_bytes()); nested.chmod(0o600)
        self.reject("FORBIDDEN", self.seal, key_file=nested)
        backup_key = self.base / "backup/key.bin"
        backup_key.write_bytes(self.key.read_bytes()); backup_key.chmod(0o600)
        self.reject("FORBIDDEN", self.seal, key_file=backup_key)

    def test_unsafe_logical_path_and_duplicate_case_refused(self):
        self.reject("FORBIDDEN", self.seal, files={"../escape": self.note})
        self.reject("INVALID_ARGUMENT", self.seal, files={"snapshot/note.md": self.note, "snapshot/NOTE.md": self.note})

    def test_ciphertext_does_not_contain_plaintext_or_key(self):
        sealed = self.seal()
        raw = self.target.read_bytes()
        self.assertNotIn(self.key.read_bytes(), raw)
        self.assertNotIn(self.note.read_bytes(), raw)
        opened = self.unseal()
        self.assertTrue(sealed["encrypted"])
        self.assertEqual(opened["state"], "unsealed_quarantine")
        self.assertEqual((self.base / "restored/snapshot/note.md").read_bytes(), self.note.read_bytes())
        self.assertEqual(set(opened["files"]), {"snapshot/note.md"})

    def test_existing_backup_and_restore_target_never_overwritten(self):
        self.seal()
        before = self.target.read_bytes()
        self.reject("CONFLICT", self.seal)
        (self.base / "restored").mkdir()
        self.reject("CONFLICT", self.unseal)
        self.assertEqual(self.target.read_bytes(), before)

    def test_extra_file_in_unsealed_target_refuses_success(self):
        self.seal()
        from kce_core.encrypted_backup import write_new
        def changed(path, data, **kwargs):
            write_new(path, data, **kwargs)
            (self.base / "restored/extra.txt").write_bytes(b"extra")
        with patch("kce_core.encrypted_backup.write_new", side_effect=changed):
            self.reject("CONFLICT", self.unseal)

    def test_ciphertext_changed_during_write_refuses_sealed_receipt(self):
        from kce_core.encrypted_backup import write_new
        def changed(path, data, **kwargs):
            write_new(path, data, **kwargs)
            path.write_bytes(b"changed ciphertext")
        with patch("kce_core.encrypted_backup.write_new", side_effect=changed):
            self.reject("CONFLICT", self.seal)

    def test_copied_key_in_source_refused(self):
        self.note.write_bytes(b"prefix" + self.key.read_bytes() + b"suffix")
        self.reject("FORBIDDEN", self.seal)

    def test_key_rotated_during_write_refuses_sealed_receipt(self):
        from kce_core.encrypted_backup import write_new
        def changed(path, data, **kwargs):
            write_new(path, data, **kwargs)
            self.key.write_bytes(AESGCM.generate_key(bit_length=256))
        with patch("kce_core.encrypted_backup.write_new", side_effect=changed):
            self.reject("CONFLICT", self.seal)


if __name__ == "__main__":
    unittest.main()
