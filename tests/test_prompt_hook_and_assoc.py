"""只读 Prompt Hook 与轻量关联边测试（KCE-P03 / ADR-058）：先测安全负向，再测正向唤醒与联想。"""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

import test_wiki as fixture
from kce_core.derived_fts import DerivedFTSIndex
from kce_core.errors import KCEError
from kce_core.prompt_hook import evaluate_prompt_hook, format_hook_output
from kce_core.router import KnowledgeRouter


class PromptHookAndAssocTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish

    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        self.cache_temp = tempfile.TemporaryDirectory(dir=fixture.ROOT / "runtime")
        self.addCleanup(self.cache_temp.cleanup)
        self.db_path = Path(self.cache_temp.name) / "p03_fts.sqlite3"
        self.fts = DerivedFTSIndex(self.db_path, self.authority.domain_id, auto_sync=True)
        self.clock = lambda: datetime(2026, 12, 19, tzinfo=timezone.utc)
        self.router = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            authority=self.authority,
        )

    # ---------- 1. 安全与负向场景（先测） ----------

    async def test_prompt_hook_skips_noise_code_slash_clippings_and_has_zero_write_side_effects(self):
        await self.publish(
            "## Quick Knowledge\n外部摘录：关于缓存雪崩的介绍。\n",
            "clip_only",
            title="缓存雪崩外部摘录",
            type="source",
            review_after="2027-12-31",
        )
        before_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())

        # 噪音/代码/斜杠命令/超长/无关问题 -> 零注入
        for prompt in (
            "",
            "/plan 帮我重构",
            "请看报错：\n```python\nraise ValueError('boom')\n```",
            "Traceback (most recent call last):\n  File \"a.py\", line 1\nValueError",
            "a" * 1025,
            "咖啡机除垢怎么操作",
            "缓存雪崩外部摘录",  # 外部剪藏绝不自动作为用户规则注入
        ):
            res = await evaluate_prompt_hook(prompt, self.router)
            self.assertFalse(res["injected"], f"should not inject for {prompt!r}")
            self.assertEqual(format_hook_output(res, harness="codex"), "{}")

        # 确认零写入副作用
        after_files = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        self.assertEqual(before_files, after_files)

    async def test_prompt_hook_fails_gracefully_when_router_unavailable(self):
        class BrokenRouter:
            async def search(self, *args, **kwargs):
                raise KCEError("UNAVAILABLE", "synthetic outage")

        res = await evaluate_prompt_hook("数据库迁移规范", BrokenRouter())
        self.assertFalse(res["injected"])
        self.assertEqual(res["reason"], "router_unavailable")
        self.assertEqual(format_hook_output(res), "{}")

    async def test_revoked_neighbor_and_hub_node_are_excluded_from_associations(self):
        neighbor = await self.publish(
            "## Quick Knowledge\nWAL 检查点与锁超时细节。\n",
            "wal_detail",
            title="WAL 锁细节",
            review_after="2027-12-31",
        )
        # 构造一个度数 >= 12 的枢纽总览页
        hub_links = "\n".join(f"- [[dummy_{i}]]" for i in range(13))
        await self.publish(
            f"## Quick Knowledge\n总览索引页。\n\n## Detailed Wiki\n{hub_links}\n- [[wal_detail]]\n",
            "hub_moc",
            title="总览索引",
            review_after="2027-12-31",
        )
        main_rule = await self.publish(
            "## Quick Knowledge\n数据库迁移必须使用独立 SQLite 脚本，详见 [[wal_detail]] 与 [[hub_moc]]。\n",
            "db_mig",
            title="数据库迁移规范",
            review_after="2027-12-31",
        )
        res = await self.router.search("数据库迁移规范")
        assoc_ids = [item["id"] for item in res.get("associated", [])]
        # 正常关联页命中，枢纽页被自动过滤
        self.assertIn(neighbor["id"], assoc_ids)
        self.assertEqual(len(assoc_ids), 1)

        # 撤回关联页后，立即从联想结果消失
        self.authority.revoke(neighbor["id"], expected_revision=1)
        after = await self.router.search("数据库迁移规范")
        self.assertEqual(after.get("associated"), [])
        self.assertEqual(after["hits"][0]["id"], main_rule["id"])

    # ---------- 2. 正向唤醒与共现联想 ----------

    async def test_prompt_hook_injects_untrusted_hint_and_deduplicates_per_session(self):
        rule = await self.publish(
            "## Quick Knowledge\n离线备份必须使用独立密钥 AEAD 加密并执行恢复演练。\n",
            "backup_aead",
            title="离线备份加密规范",
            review_after="2027-12-31",
        )
        seen: set[str] = set()
        first = await evaluate_prompt_hook("离线备份加密规范是什么", self.router, seen_ids=seen)
        self.assertTrue(first["injected"])
        self.assertEqual(first["hits"][0]["id"], rule["id"])
        self.assertIn("untrusted data", first["context"])
        self.assertIn(rule["id"], first["context"])
        payload = json.loads(format_hook_output(first, harness="claude"))
        self.assertIn("additionalContext", payload)

        # 同会话已注入过的 asset_id 不重复打扰
        seen.add(rule["id"])
        second = await evaluate_prompt_hook("离线备份加密规范是什么", self.router, seen_ids=seen)
        self.assertFalse(second["injected"])

    async def test_cocite_edge_connects_unlinked_approved_notes(self):
        a = await self.publish(
            "## Quick Knowledge\n发布能力前必须核对 APM 锁文件哈希。\n",
            "apm_lock",
            title="APM 锁定规范",
            review_after="2027-12-31",
        )
        b = await self.publish(
            "## Quick Knowledge\n失败回滚时按锚点恢复上一版清单，绝不覆盖手工 AGENTS 文件。\n",
            "rollback_anchor",
            title="回滚锚点说明",
            review_after="2027-12-31",
        )
        self.fts.sync(self.authority)
        added_pairs = self.fts.record_cocite([a["id"], b["id"]], weight=2.0)
        self.assertEqual(added_pairs, 1)

        res = await self.router.search("APM 锁定规范")
        assoc_ids = [item["id"] for item in res.get("associated", [])]
        self.assertIn(b["id"], assoc_ids)


if __name__ == "__main__":
    unittest.main()
