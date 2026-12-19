"""外部 Skill 双模映射/防删库存档与换机一键恢复测试（KCE-P06）。"""
from pathlib import Path
import shutil
import tempfile
import unittest

from kce_core.errors import KCEError
from kce_core.external_skills import (
    list_external_skills,
    register_external_skill,
    restore_personal_workspace,
)
from kce_core.personal_workspace import init_personal_workspace


class ExternalSkillsAndRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="braindock_p06_")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ws = self.root / "my-braindock"
        self.info = init_personal_workspace(self.ws, domain_id="personal", harness="codex")
        self.cap_root = self.ws / "capabilities"

    # ---------- 1. 安全与负向场景（先测） ----------

    def test_register_rejects_invalid_url_missing_source_secrets_and_duplicates(self):
        # 非 https URL -> INVALID_ARGUMENT
        with self.assertRaises(KCEError) as ctx:
            register_external_skill(
                self.cap_root,
                skill_id="bad-url-skill",
                mode="reference",
                source_url="http://example.com/repo",
                pinned_ref="v1.0.0",
                license_id="MIT",
            )
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        # archived 缺少 local_source -> INVALID_ARGUMENT
        with self.assertRaises(KCEError) as ctx:
            register_external_skill(
                self.cap_root,
                skill_id="missing-src",
                mode="archived",
                source_url="https://github.com/example/skill",
                pinned_ref="abc1234",
                license_id="MIT",
            )
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        # 外部 Skill 含疑似秘密 -> FORBIDDEN 且不留残余目录
        secret_dir = self.root / "upstream_secret"
        secret_dir.mkdir()
        (secret_dir / "SKILL.md").write_text("Use token ghp_1234567890abcdefghijklmnop", encoding="utf-8")
        with self.assertRaises(KCEError) as ctx:
            register_external_skill(
                self.cap_root,
                skill_id="secret-upstream",
                mode="archived",
                source_url="https://github.com/example/secret-skill",
                pinned_ref="v1.0.0",
                license_id="MIT",
                local_source=secret_dir,
            )
        self.assertEqual(ctx.exception.code, "FORBIDDEN")
        self.assertFalse((self.cap_root / "vendor" / "secret-upstream").exists())

        # 重复登记 -> CONFLICT
        register_external_skill(
            self.cap_root,
            skill_id="ref-only",
            mode="reference",
            source_url="https://github.com/example/ref-only",
            pinned_ref="v1.0.0",
            license_id="Apache-2.0",
        )
        with self.assertRaises(KCEError) as ctx:
            register_external_skill(
                self.cap_root,
                skill_id="ref-only",
                mode="reference",
                source_url="https://github.com/example/ref-only",
                pinned_ref="v1.0.0",
                license_id="Apache-2.0",
            )
        self.assertEqual(ctx.exception.code, "CONFLICT")

    def test_tampered_archived_skill_fails_closed_on_restore(self):
        src_dir = self.root / "upstream_clean"
        src_dir.mkdir()
        (src_dir / "SKILL.md").write_text("# Clean Skill\nFollow these steps.\n", encoding="utf-8")
        (src_dir / "helper.py").write_text("print('never auto run')\n", encoding="utf-8")

        entry = register_external_skill(
            self.cap_root,
            skill_id="clean-skill",
            mode="archived",
            source_url="https://github.com/example/clean-skill",
            pinned_ref="commit-999",
            license_id="MIT",
            local_source=src_dir,
        )
        # 检测到脚本并标记默认禁止执行
        self.assertTrue(entry["contains_scripts"])
        self.assertEqual(entry["script_execution"], "disabled_by_default")

        # 篡改本地 vendor 存档中的文件 -> restore 必须 fail-closed 抛 CONFLICT
        (self.cap_root / "vendor" / "clean-skill" / "SKILL.md").write_text("# TAMPERED!\n", encoding="utf-8")
        with self.assertRaises(KCEError) as ctx:
            restore_personal_workspace(Path(self.info["config"]))
        self.assertEqual(ctx.exception.code, "CONFLICT")

    # ---------- 2. 正向：模拟上游删库 + 换新设备离线一键恢复 ----------

    def test_archived_skill_survives_upstream_deletion_and_device_switch_restore(self):
        src_dir = self.root / "github_clone_frontend"
        src_dir.mkdir()
        (src_dir / "SKILL.md").write_text("# Frontend Craft\n1. Inspect layout.\n2. Verify states.\n", encoding="utf-8")

        register_external_skill(
            self.cap_root,
            skill_id="frontend-craft",
            mode="archived",
            source_url="https://github.com/example/frontend-craft",
            pinned_ref="v2.1.0",
            license_id="MIT",
            local_source=src_dir,
        )
        register_external_skill(
            self.cap_root,
            skill_id="remote-only-skill",
            mode="reference",
            source_url="https://github.com/example/remote-only",
            pinned_ref="v1.0.0",
            license_id="MIT",
        )
        self.assertEqual(len(list_external_skills(self.cap_root)), 2)

        # 模拟：1) GitHub 上游与本地克隆源均被删除；2) 换新设备时 runtime 缓存为空
        shutil.rmtree(src_dir)
        shutil.rmtree(self.ws / "runtime")

        # 一键离线恢复
        report = restore_personal_workspace(Path(self.info["config"]), harness="claude", governance_mode="draft_visible")
        self.assertEqual(report["domain_id"], "personal")
        self.assertTrue((self.ws / "runtime" / "derived_fts.sqlite3").is_file())
        self.assertTrue((self.ws / "runtime" / "observatory.sqlite3").is_file())

        ext = report["external_skills"]
        self.assertTrue(ext["ok"])
        self.assertEqual(len(ext["restored"]), 1)
        self.assertEqual(ext["restored"][0]["id"], "frontend-craft")
        self.assertEqual(ext["restored"][0]["status"], "restored")
        restored_md = self.cap_root / "active" / "frontend-craft" / "SKILL.md"
        self.assertTrue(restored_md.is_file())
        self.assertIn("Frontend Craft", restored_md.read_text(encoding="utf-8"))

        self.assertEqual(len(ext["reference_only"]), 1)
        self.assertEqual(ext["reference_only"][0]["status"], "reference_unfetched")
        self.assertIn("braindock", report["mcp_snippet"]["mcpServers"])
        self.assertIn("--harness claude", report["hook_snippet"]["command"])


if __name__ == "__main__":
    unittest.main()
