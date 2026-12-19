"""AWR 启发 DX 增强的负向与正向确定性测试：模块隔离入口、status 体检、overview 静态总览与分层帮助。"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from kce_core.errors import KCEError
from kce_core.external_skills import register_external_skill
from kce_core.personal_governance import append_personal_clue
from kce_core.personal_workspace import init_personal_workspace
from kce_core.workspace_status import render_workspace_overview, workspace_status

ROOT = Path(__file__).resolve().parents[1]


class AWRInspiredDXTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="braindock_dx_")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ws = self.root / "ws"
        self.info = init_personal_workspace(
            self.ws,
            domain_id="personal",
            harness="codex",
            governance_mode="draft_visible",
        )
        self.cfg = Path(self.info["config"])

    # ---------- 1. 负向测试：模块入口强制 -I、overview 禁符号链接与防 XSS、status 只读检出篡改 ----------

    def test_module_entrypoints_enforce_isolated_python(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "packages")

        mcp_res = subprocess.run(
            [sys.executable, "-m", "kce_core.entrypoints.mcp", "--config", str(self.cfg)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(mcp_res.returncode, 3)

        rev_res = subprocess.run(
            [sys.executable, "-m", "kce_core.entrypoints.reviewer", "principal", "--config", str(self.cfg)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(rev_res.returncode, 3)
        self.assertIn("FORBIDDEN", rev_res.stdout)

        hook_res = subprocess.run(
            [sys.executable, "-m", "kce_core.entrypoints.hook", "--config", str(self.cfg)],
            input=json.dumps({"prompt": "任意问题"}),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(hook_res.returncode, 0)
        self.assertEqual(hook_res.stdout.strip(), "{}")

    def test_status_detects_missing_fts_and_tampered_skill_without_mutating(self):
        src_dir = self.root / "ext_skill"
        src_dir.mkdir()
        (src_dir / "SKILL.md").write_text("# Safe Skill\nVerify outputs.\n", encoding="utf-8")
        register_external_skill(
            self.ws / "capabilities",
            skill_id="safe-skill",
            mode="archived",
            source_url="https://github.com/example/safe-skill",
            pinned_ref="v1.0.0",
            license_id="MIT",
            local_source=src_dir,
        )
        # 删除 FTS5 并篡改归档 Skill
        fts_file = self.ws / "runtime" / "derived_fts.sqlite3"
        fts_file.unlink()
        archived_md = self.ws / "capabilities" / "vendor" / "safe-skill" / "SKILL.md"
        archived_md.write_text("# Tampered\n", encoding="utf-8")

        st = workspace_status(self.cfg)
        self.assertFalse(st["healthy"])
        self.assertFalse(st["fts"]["exists"])
        self.assertFalse(st["external_skills"]["ok"])
        self.assertEqual(st["external_skills"]["failed_count"], 1)
        # 严格只读：不得在 status 中偷偷重建 FTS5
        self.assertFalse(fts_file.exists())

    def test_overview_rejects_symlink_output_and_never_renders_raw_clues(self):
        secret_body = "UNIQUE_CLUE_SENTINEL_DO_NOT_LEAK_TO_HTML <script>alert(1)</script>"
        clock = lambda: datetime(2026, 12, 20, 0, 0, 0, tzinfo=timezone.utc)
        for _ in range(3):
            append_personal_clue(
                self.ws / "knowledge",
                "personal",
                f"数据库迁移检查：{secret_body}",
                kind="correction",
                source="codex",
                clock=clock,
            )

        out = render_workspace_overview(self.cfg)
        html_text = Path(out["output_path"]).read_text(encoding="utf-8")
        self.assertNotIn("UNIQUE_CLUE_SENTINEL_DO_NOT_LEAK_TO_HTML", html_text)
        self.assertNotIn("<script>alert(1)</script>", html_text)
        self.assertNotIn("http://", html_text)
        self.assertNotIn("https://", html_text)

        # 符号链接输出路径拒绝
        outside = self.root / "outside.html"
        outside.write_text("keep", encoding="utf-8")
        link = self.ws / "runtime" / "evil.html"
        try:
            link.symlink_to(outside)
        except OSError:
            pass
        else:
            with self.assertRaises(KCEError) as err:
                render_workspace_overview(self.cfg, output_path=link)
            self.assertEqual(err.exception.code, "FORBIDDEN")

    # ---------- 2. 正向测试：CLI status / overview / 分层 --help ----------

    def test_cli_status_overview_and_grouped_help(self):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "packages")

        help_res = subprocess.run(
            [sys.executable, "-m", "kce_core", "--help"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_res.returncode, 0)
        self.assertIn("Daily workspace:", help_res.stdout)
        self.assertIn("Governance & maintenance:", help_res.stdout)

        st_res = subprocess.run(
            [sys.executable, "-m", "kce_core", "status", "--config", str(self.cfg)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(st_res.returncode, 0, st_res.stderr)
        st_payload = json.loads(st_res.stdout)
        self.assertTrue(st_payload["ok"])
        self.assertTrue(st_payload["data"]["healthy"])

        ov_res = subprocess.run(
            [sys.executable, "-m", "kce_core", "overview", "--config", str(self.cfg)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ov_res.returncode, 0, ov_res.stderr)
        ov_payload = json.loads(ov_res.stdout)
        self.assertTrue(ov_payload["ok"])
        self.assertTrue(Path(ov_payload["data"]["output_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
