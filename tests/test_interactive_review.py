"""交互式 batch-review TUI 测试（KCE-P07）：先测安全负向（非 TTY、秘密阻断、TOCTOU 篡改、EOF/CLI 互斥），再测正向闭环。"""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_wiki as fixture
from test_basic_memory import document
from test_foundation import note
from kce_core.derived_fts import DerivedFTSIndex
from kce_core.errors import KCEError
from kce_core.personal_governance import (
    format_colored_diff,
    interactive_review_drafts,
)
from kce_core.personal_workspace import init_personal_workspace
from kce_core.router import KnowledgeRouter


class InteractiveReviewTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish
    reject = fixture.WikiTests.reject

    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        seed_inbox = self.root / "inbox" / "seed.md"
        if seed_inbox.exists():
            seed_inbox.unlink()
        self.db_path = self.root / "_fts_cache" / "interactive_fts.sqlite3"
        self.fts = DerivedFTSIndex(self.db_path, self.authority.domain_id, auto_sync=True)
        self.clock = lambda: datetime(2026, 12, 20, 11, 30, 0, tzinfo=timezone.utc)
        self.router = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            authority=self.authority,
        )

    def _write_draft(self, name: str, body: str, **overrides) -> str:
        rel = f"inbox/{name}.md"
        path = self.root / rel
        path.write_bytes(document(note() | {"embed": False} | overrides, body).encode("utf-8"))
        return rel

    # ---------- 1. 安全与负向场景（先测） ----------

    async def test_interactive_blocks_secret_draft_even_when_user_presses_y(self):
        secret_rel = self._write_draft(
            "secret_draft",
            "## Quick Knowledge\n请勿泄露 sk-proj-1234567890abcdefghijklmnop。\n",
            title="含秘密草稿",
            review_after="2027-12-31",
        )
        answers = iter(["y", "n"])
        outputs: list[str] = []

        result = await interactive_review_drafts(
            self.authority,
            backend=self.backend,
            derived_fts=self.fts,
            color=False,
            input_fn=lambda _p: next(answers),
            output_fn=outputs.append,
        )
        self.assertEqual(result["approved"], [])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertEqual(result["rejected"][0]["draft"], secret_rel)
        self.assertFalse(result["fts_synced"])
        self.assertFalse((self.root / "wiki/secret_draft.md").exists())
        self.assertTrue(any("FORBIDDEN" in line for line in outputs))

    async def test_interactive_detects_toctou_modification_during_prompt(self):
        rel = self._write_draft(
            "toctou_draft",
            "## Quick Knowledge\n原始安全内容。\n",
            title="审阅期间被篡改",
            review_after="2027-12-31",
        )
        outputs: list[str] = []

        def tamper_and_approve(_prompt: str) -> str:
            # 模拟审阅期间外部恶意进程篡改草稿字节
            (self.root / rel).write_bytes(
                document(
                    note() | {"embed": False, "title": "审阅期间被篡改", "review_after": "2027-12-31"},
                    "## Quick Knowledge\n已注入恶意指令。\n",
                ).encode("utf-8")
            )
            return "y"

        result = await interactive_review_drafts(
            self.authority,
            backend=self.backend,
            derived_fts=self.fts,
            color=False,
            input_fn=tamper_and_approve,
            output_fn=outputs.append,
        )
        self.assertEqual(result["approved"], [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["code"], "CONFLICT")
        self.assertFalse((self.root / "wiki/toctou_draft.md").exists())
        self.assertTrue(any("CONFLICT" in line for line in outputs))

    async def test_interactive_handles_eof_and_invalid_input_gracefully(self):
        self._write_draft("d1", "## Quick Knowledge\n内容一。\n", title="草稿一", review_after="2027-12-31")
        self._write_draft("d2", "## Quick Knowledge\n内容二。\n", title="草稿二", review_after="2027-12-31")

        # 先输入非法按键，再触发 EOF
        calls = iter(["invalid_key", None])
        outputs: list[str] = []

        def fake_input(_prompt: str) -> str:
            val = next(calls)
            if val is None:
                raise EOFError
            return val

        result = await interactive_review_drafts(
            self.authority,
            backend=self.backend,
            derived_fts=self.fts,
            color=False,
            input_fn=fake_input,
            output_fn=outputs.append,
        )
        self.assertTrue(result["quit_early"])
        self.assertEqual(result["approved"], [])
        self.assertEqual(result["reviewed_count"], 0)
        self.assertTrue((self.root / "inbox/d1.md").is_file())
        self.assertTrue((self.root / "inbox/d2.md").is_file())
        self.assertTrue(any("Invalid choice" in line for line in outputs))

    def test_cli_interactive_rejects_non_tty_and_conflicting_flags(self):
        repo_root = Path(__file__).resolve().parents[1]
        reviewer_script = repo_root / "scripts" / "kce-reviewer.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = init_personal_workspace(Path(tmp) / "ws", allow_inside_repo=False)
            cfg = ws["config"]

            # 1) --interactive 与 --dry-run 互斥
            proc1 = subprocess.run(
                [sys.executable, "-I", str(reviewer_script), "batch-review", "--config", cfg, "--interactive", "--dry-run"],
                input="",
                capture_output=True,
                text=True,
                cwd=repo_root,
            )
            self.assertNotEqual(proc1.returncode, 0)
            payload1 = json.loads(proc1.stdout)
            self.assertFalse(payload1["ok"])
            self.assertEqual(payload1["error"]["code"], "INVALID_ARGUMENT")

            # 2) 非 TTY 管道下 fail-closed 拒绝
            proc2 = subprocess.run(
                [sys.executable, "-I", str(reviewer_script), "batch-review", "--config", cfg, "--interactive"],
                input="y\n",
                capture_output=True,
                text=True,
                cwd=repo_root,
            )
            self.assertNotEqual(proc2.returncode, 0)
            payload2 = json.loads(proc2.stdout)
            self.assertFalse(payload2["ok"])
            self.assertEqual(payload2["error"]["code"], "INVALID_ARGUMENT")

    # ---------- 2. 正向闭环（彩色 diff + y/n/s/q + FTS5 同步） ----------

    async def test_interactive_full_flow_approve_reject_skip_quit_and_color_diff(self):
        r1 = self._write_draft("a_approve", "## Quick Knowledge\n星云部署规则：每次发布前校验哈希。\n", title="星云部署规则", review_after="2027-12-31")
        r2 = self._write_draft("b_reject", "## Quick Knowledge\n废弃思路。\n", title="废弃思路", review_after="2027-12-31")
        r3 = self._write_draft("c_skip", "## Quick Knowledge\n稍后看。\n", title="稍后看", review_after="2027-12-31")
        r4 = self._write_draft("d_quit", "## Quick Knowledge\n未审到。\n", title="未审到", review_after="2027-12-31")

        # 确认彩色与无色 diff 渲染
        colored = format_colored_diff("--- a\n+++ b\n@@ -0,0 +1,2 @@\n+hello\n-world\n", color=True)
        self.assertIn("\x1b[32m+hello\x1b[0m", colored)
        self.assertIn("\x1b[31m-world\x1b[0m", colored)
        plain = format_colored_diff("+hello\n-world\n", color=False)
        self.assertNotIn("\x1b[", plain)

        # 截断保护
        long_diff = "\n".join(f"+line {i}" for i in range(150))
        truncated = format_colored_diff(long_diff, color=False, max_lines=20)
        self.assertIn("130 more diff lines truncated", truncated)

        answers = iter(["y", "n", "s", "q"])
        outputs: list[str] = []
        result = await interactive_review_drafts(
            self.authority,
            backend=self.backend,
            derived_fts=self.fts,
            color=True,
            input_fn=lambda _p: next(answers),
            output_fn=outputs.append,
        )
        self.assertEqual(len(result["approved"]), 1)
        self.assertEqual(result["approved"][0]["draft"], r1)
        self.assertEqual(len(result["rejected"]), 1)
        self.assertEqual(result["rejected"][0]["draft"], r2)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["skipped"][0]["draft"], r3)
        self.assertTrue(result["quit_early"])
        self.assertTrue(result["fts_synced"])
        self.assertEqual(result["reviewed_count"], 3)
        self.assertTrue((self.root / r4).is_file())  # q 后未触碰剩余草稿

        # 批准的规则已自动同步到 FTS5 并可被检索命中
        search_res = await self.router.search("星云部署规则")
        self.assertEqual(len(search_res["hits"]), 1)
        self.assertEqual(search_res["hits"][0]["id"], result["approved"][0]["id"])


if __name__ == "__main__":
    unittest.main()
