"""派生 SQLite FTS5 索引与受控 Router 集成测试（KCE-P01 / ADR-058）。

先测失败与安全场景（未审草稿、撤权即时失效、跨域拒绝、坏库/缺库 fail-closed、
过期证据、预算超限、中文生字/库外词诚实拒答、外部剪藏分离），再测正向召回与排序。
"""
from datetime import datetime, timezone
from pathlib import Path
import unittest

import test_wiki as fixture
from kce_core.derived_fts import DerivedFTSIndex
from kce_core.errors import KCEError
from kce_core.router import KnowledgeRouter


class DerivedFTSTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish
    reject = fixture.WikiTests.reject

    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        self.db_dir = self.root / "_fts_cache"
        self.db_path = self.db_dir / "derived_fts.sqlite3"
        self.fts = DerivedFTSIndex(self.db_path, self.authority.domain_id, auto_sync=True)
        self.router = KnowledgeRouter(
            self.service,
            clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc),
            derived_fts=self.fts,
            authority=self.authority,
        )

    # ---------- 1. 安全与失败场景（先测） ----------

    async def test_unapproved_draft_is_never_indexed_or_returned(self):
        draft_path = self.root / "inbox" / "unapproved_secret_rule.md"
        draft_path.parent.mkdir(parents=True, exist_ok=True)
        draft_path.write_text(
            "---\nid: KB-DRAFT-ONLY\ntitle: 未审核草稿秘籍\ntype: wiki\nstatus: draft\n"
            "domain: personal\nconfidence: validated\nupdated_at: 2026-12-01\n---\n\n"
            "## Quick Knowledge\n包含独一无二的未审核暗语 xylophone_secret。\n",
            encoding="utf-8",
        )
        sync_stats = self.fts.sync(self.authority)
        self.assertEqual(sync_stats["total"], 1)  # 仅已批准的 seed
        result = await self.router.search("xylophone_secret")
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["reason"], "no_match")

    async def test_revocation_invalidates_immediately_and_stale_fails_closed(self):
        result = await self.router.search("合成")
        self.assertEqual(len(result["hits"]), 1)

        # 撤回后：auto_sync=False 必须 fail-closed 抛 STALE_INDEX
        self.authority.revoke(self.identifier, expected_revision=1)
        strict_fts = DerivedFTSIndex(self.db_path, self.authority.domain_id, auto_sync=False)
        strict_router = KnowledgeRouter(
            self.service,
            clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc),
            derived_fts=strict_fts,
            authority=self.authority,
        )
        await self.reject("STALE_INDEX", strict_router.search("合成"))

        # auto_sync=True 同步移除撤回条目并诚实返回空结果
        after = await self.router.search("合成")
        self.assertEqual(after["hits"], [])
        self.assertEqual(after["reason"], "no_match")

    async def test_cross_domain_and_corrupt_or_missing_index_fail_closed(self):
        other_fts = DerivedFTSIndex(self.root.parent / "other.sqlite3", "company")
        with self.assertRaises(KCEError) as ctx:
            KnowledgeRouter(self.service, derived_fts=other_fts, authority=self.authority)
        self.assertEqual(ctx.exception.code, "FORBIDDEN")

        with self.assertRaises(KCEError) as ctx:
            other_fts.sync(self.authority)
        self.assertEqual(ctx.exception.code, "FORBIDDEN")

        # 缺失库且 auto_sync=False -> UNAVAILABLE
        missing_fts = DerivedFTSIndex(self.root.parent / "missing.sqlite3", self.authority.domain_id, auto_sync=False)
        with self.assertRaises(KCEError) as ctx:
            missing_fts.search("合成", authority=self.authority)
        self.assertEqual(ctx.exception.code, "UNAVAILABLE")

        # 坏库文件 -> UNAVAILABLE（绝不旁路读原文）
        corrupt_path = self.root.parent / "corrupt.sqlite3"
        corrupt_path.write_bytes(b"NOT A SQLITE DATABASE" * 16)
        corrupt_fts = DerivedFTSIndex(corrupt_path, self.authority.domain_id, auto_sync=False)
        corrupt_router = KnowledgeRouter(self.service, derived_fts=corrupt_fts, authority=self.authority)
        await self.reject("UNAVAILABLE", corrupt_router.search("合成"))

    async def test_expired_review_after_and_budget_exceeded(self):
        await self.publish(fixture.BODY, "expired", id="KB-EXPIRED-FTS", review_after="2026-11-30")
        self.authority.revoke(self.identifier, expected_revision=1)
        result = await self.router.search("合成")
        self.assertEqual(result["hits"], [])
        self.assertEqual(result["reason"], "evidence_required")

        await self.publish(fixture.BODY, "fresh", id="KB-FRESH-FTS", review_after="2027-01-01")
        budget_res = await self.router.search("合成", budget_tokens=1)
        self.assertEqual(budget_res["hits"], [])
        self.assertEqual(budget_res["reason"], "budget_exceeded")
        self.assertTrue(budget_res["partial"])

    async def test_honest_refusal_on_alien_cjk_chars_and_outside_latin_words(self):
        await self.publish(
            "## Quick Knowledge\n定时任务必须记录独立日志文件，禁止静默失败。\n",
            "cron_rule",
            id="KB-CRON-RULE",
            title="定时任务日志规范",
        )
        # 问句借用了库里的“定时”，但核心对象“咖啡机除垢”含库外生字 -> 诚实拒答
        res_alien = await self.router.search("咖啡机定时除垢怎么操作")
        self.assertEqual(res_alien["hits"], [])
        self.assertEqual(res_alien["reason"], "no_match")
        self.assertEqual(res_alien.get("refusal_reason"), "alien_chars")

        # 问句借用了库里的“定时”“日志”，但核心拉丁词“kubernetes”整库未出现 -> 诚实拒答
        res_latin = await self.router.search("kubernetes 定时日志")
        self.assertEqual(res_latin["hits"], [])
        self.assertEqual(res_latin["reason"], "no_match")
        self.assertEqual(res_latin.get("refusal_reason"), "outside_words")

    async def test_reference_clipping_is_flagged_and_ranked_below_owned_knowledge(self):
        await self.publish(
            "## Quick Knowledge\n外部文章摘录：关于缓存雪崩的通用介绍。\n",
            "clip_cache",
            id="SRC-CLIP-CACHE",
            title="缓存雪崩外部摘录",
            type="source",
        )
        only_ref = await self.router.search("缓存雪崩")
        self.assertEqual(len(only_ref["hits"]), 1)
        self.assertTrue(only_ref.get("reference_only"))
        self.assertEqual(only_ref["hits"][0]["source_kind"], "reference")

        # 再发布一篇自有知识页，自有知识页应排在参考剪藏之前且 reference_only=False
        owned = await self.publish(
            "## Quick Knowledge\n自有规范：关于缓存雪崩的通用介绍与降级策略。\n",
            "owned_cache",
            id="KB-OWNED-CACHE",
            title="缓存雪崩处理规范",
        )
        mixed = await self.router.search("缓存雪崩")
        self.assertFalse(mixed.get("reference_only"))
        self.assertEqual(mixed["hits"][0]["id"], owned["id"])
        self.assertEqual(mixed["hits"][0]["source_kind"], "knowledge")

    # ---------- 2. 正向检索质量与可重建性 ----------

    async def test_cjk_bigram_precision_beats_unigram_false_match_and_handles_natural_chinese(self):
        # 噪音页：零散出现“数”“据”“库”“迁”“移”，但完全没有连续词“数据库迁移”
        await self.publish(
            "## Quick Knowledge\n统计数量并据实汇报，仓库巡检时请移动多余箱子。\n",
            "noise_chars",
            id="KB-NOISE-CHARS",
            title="仓库日常巡检",
        )
        # 目标页：包含真实主题“数据库迁移规范”
        target = await self.publish(
            "## Quick Knowledge\n数据库迁移必须使用独立 SQLite 迁移脚本并在 WAL 模式下校验版本。\n",
            "db_migration",
            id="KB-DB-MIGRATION",
            title="数据库迁移规范",
        )
        # 带自然语言停用词的长问句（旧单字覆盖率会因“请问/之前/定的/是什么”被拉低或误中噪音页）
        result = await self.router.search("请问我之前定的数据库迁移规范是什么")
        self.assertGreaterEqual(len(result["hits"]), 1)
        self.assertEqual(result["hits"][0]["id"], target["id"])
        self.assertEqual(result["hits"][0]["score_method"], "derived_fts5_bm25_with_quality_heat_not_confidence")

    async def test_index_is_disposable_and_rebuilds_cleanly_after_deletion(self):
        published = await self.publish(
            "## Quick Knowledge\n所有备份必须使用独立密钥 AEAD 加密。\n",
            "backup_rule",
            title="加密备份原则",
        )
        first = await self.router.search("加密备份原则")
        self.assertEqual(first["hits"][0]["id"], published["id"])

        # 直接删除派生 SQLite 文件，下次查询自动无损重建
        self.db_path.unlink()
        rebuilt = await self.router.search("加密备份原则")
        self.assertEqual(rebuilt["hits"][0]["id"], published["id"])


if __name__ == "__main__":
    unittest.main()
