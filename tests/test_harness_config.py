"""Harness 配置校验与安全合并安装器测试（KCE-P09）：先测负向与安全边界，再测 dry-run/apply/备份/校验闭环。"""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kce_core.cli import main as cli_main
from kce_core.errors import KCEError
from kce_core.harness_config import check_harness_config, install_harness_config
from kce_core.personal_workspace import init_personal_workspace


class HarnessConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.ws = init_personal_workspace(self.base / "ws", allow_inside_repo=False)
        self.cfg = Path(self.ws["config"])

    def tearDown(self):
        self._tmp.cleanup()

    # ---------- 1. 安全与负向场景（先测） ----------

    def test_check_detects_missing_isolated_flag_broken_paths_and_secrets(self):
        # 1) 文件不存在
        res_missing = check_harness_config(self.cfg, self.base / "missing.json")
        self.assertFalse(res_missing["valid"])
        self.assertTrue(any("target_missing" in i for i in res_missing["issues"]))

        # 2) 非法 JSON
        bad_json = self.base / "bad.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        res_bad = check_harness_config(self.cfg, bad_json)
        self.assertFalse(res_bad["valid"])
        self.assertTrue(any("invalid_json" in i for i in res_bad["issues"]))

        # 3) 缺少 -I 隔离参数、坏命令路径与参数中含疑似秘密
        unsafe_cfg = self.base / "unsafe.json"
        unsafe_cfg.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "braindock": {
                            "command": "/nonexistent/python999",
                            "args": [
                                "-m",
                                "kce_core.entrypoints.mcp",
                                "--config",
                                str(self.base / "no_such_config.yaml"),
                                "--token",
                                "sk-proj-1234567890abcdefghijklmnop",
                            ],
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        res_unsafe = check_harness_config(self.cfg, unsafe_cfg)
        self.assertFalse(res_unsafe["valid"])
        joined = " ".join(res_unsafe["issues"])
        self.assertIn("missing_isolated_flag", joined)
        self.assertIn("command_not_found", joined)
        self.assertIn("config_not_found", joined)
        self.assertIn("secret_in_args", joined)

    def test_install_refuses_corrupt_json_and_never_modifies_in_dry_run(self):
        corrupt = self.base / "corrupt.json"
        corrupt.write_text("{broken", encoding="utf-8")
        with self.assertRaises(KCEError) as ctx:
            install_harness_config(self.cfg, corrupt, apply=True)
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")
        self.assertEqual(corrupt.read_text(encoding="utf-8"), "{broken")

        # 默认 dry-run（apply=False）绝不创建或修改目标文件
        dry_target = self.base / "dry_mcp.json"
        dry_res = install_harness_config(self.cfg, dry_target, apply=False)
        self.assertFalse(dry_res["applied"])
        self.assertFalse(dry_target.exists())

    # ---------- 2. 正向闭环（保留既有服务 + 备份 + 原子写入 + CLI check/install） ----------

    def test_install_preserves_existing_servers_creates_backup_and_passes_check(self):
        target = self.base / "claude_mcp.json"
        original_obj = {
            "theme": "dark",
            "mcpServers": {
                "other_tool": {"command": "node", "args": ["server.js"]},
            },
        }
        target.write_text(json.dumps(original_obj, indent=2), encoding="utf-8")

        # 通过 CLI 执行 install --apply
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            code = cli_main([
                "harness", "install",
                "--config", str(self.cfg),
                "--target", str(target),
                "--harness", "claude",
                "--governance-mode", "draft_visible",
                "--apply",
            ])
        self.assertEqual(code, 0)
        install_payload = json.loads(buf.getvalue())
        self.assertTrue(install_payload["ok"])
        self.assertTrue(install_payload["data"]["applied"])
        self.assertEqual(install_payload["data"]["preserved_servers"], ["other_tool"])
        bak = Path(install_payload["data"]["backup_path"])
        self.assertTrue(bak.is_file())
        self.assertEqual(json.loads(bak.read_text(encoding="utf-8")), original_obj)

        # 验证既有字段与其他 MCP 服务完好保留
        merged = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(merged["theme"], "dark")
        self.assertIn("other_tool", merged["mcpServers"])
        self.assertIn("braindock", merged["mcpServers"])
        self.assertIn("-I", merged["mcpServers"]["braindock"]["args"])

        # 通过 CLI 执行 check 校验应全部通过
        buf2 = io.StringIO()
        with patch("sys.stdout", buf2):
            code2 = cli_main([
                "harness", "check",
                "--config", str(self.cfg),
                "--target", str(target),
                "--harness", "claude",
            ])
        self.assertEqual(code2, 0)
        check_payload = json.loads(buf2.getvalue())
        self.assertTrue(check_payload["ok"])
        self.assertTrue(check_payload["data"]["valid"])
        self.assertEqual(check_payload["data"]["issues"], [])


if __name__ == "__main__":
    unittest.main()
