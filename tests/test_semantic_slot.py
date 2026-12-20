"""可选语义向量插件槽位测试（KCE-P08 / ADR-059）：先测安全负向与降级，再测同义召回与混合检索。"""
from datetime import datetime, timezone
import math
import unittest

import test_wiki as fixture
from test_basic_memory import document
from test_foundation import note
from kce_core.derived_fts import DerivedFTSIndex
from kce_core.errors import KCEError
from kce_core.router import KnowledgeRouter
from kce_core.semantic_slot import (
    LocalCharNgramEmbeddingProvider,
    SemanticVectorIndex,
    inspect_semantic_readonly,
)


class _CloudStubProvider:
    provider_id = "cloud_embed"
    model_id = "cloud-v1"
    dimension = 4
    is_cloud = True

    def embed_texts(self, texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class _BrokenProvider:
    def __init__(self, mode: str):
        self.provider_id = "broken_local"
        self.model_id = "broken-v1"
        self.dimension = 4
        self.is_cloud = False
        self.mode = mode

    def embed_texts(self, texts):
        if self.mode == "raise":
            raise RuntimeError("model crashed")
        if self.mode == "nan":
            return [[math.nan, 0.0, 0.0, 0.0] for _ in texts]
        if self.mode == "wrong_dim":
            return [[1.0, 0.0] for _ in texts]
        if self.mode == "zero":
            return [[0.0, 0.0, 0.0, 0.0] for _ in texts]
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class _SynonymLocalProvider:
    """确定性本地同义词测试桩：将“灰度切流”与“发布策略”映射到同一向量方向。"""

    provider_id = "synonym_stub"
    model_id = "syn-v1"
    dimension = 4
    is_cloud = False

    def embed_texts(self, texts):
        out = []
        for text in texts:
            if any(k in text for k in ("灰度切流", "发布策略", "rollout", "canary")):
                out.append([1.0, 0.0, 0.0, 0.0])
            elif any(k in text for k in ("数据库", "sqlite", "wal")):
                out.append([0.0, 1.0, 0.0, 0.0])
            else:
                out.append([0.0, 0.0, 1.0, 0.0])
        return out


class SemanticSlotTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish
    reject = fixture.WikiTests.reject

    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        self.fts_path = self.root / "_fts_cache" / "fts.sqlite3"
        self.sem_path = self.root / "_fts_cache" / "semantic.sqlite3"
        self.fts = DerivedFTSIndex(self.fts_path, self.authority.domain_id, auto_sync=True)
        self.clock = lambda: datetime(2026, 12, 20, 11, 30, 0, tzinfo=timezone.utc)

    # ---------- 1. 安全与负向场景（先测） ----------

    async def test_cloud_provider_blocked_by_default_and_cross_domain_forbidden(self):
        with self.assertRaises(KCEError) as ctx:
            SemanticVectorIndex(self.sem_path, self.authority.domain_id, _CloudStubProvider())
        self.assertEqual(ctx.exception.code, "FORBIDDEN")

        # 跨域语义索引在 Router 与 sync 中一律 FORBIDDEN
        other_sem = SemanticVectorIndex(
            self.root / "_fts_cache" / "other.sqlite3",
            "other-domain",
            LocalCharNgramEmbeddingProvider(dimension=32),
        )
        with self.assertRaises(KCEError) as ctx2:
            KnowledgeRouter(self.service, derived_fts=self.fts, semantic_index=other_sem, authority=self.authority)
        self.assertEqual(ctx2.exception.code, "FORBIDDEN")
        with self.assertRaises(KCEError) as ctx3:
            other_sem.sync(self.authority)
        self.assertEqual(ctx3.exception.code, "FORBIDDEN")

    async def test_broken_provider_and_corrupt_db_degrade_cleanly_to_fts5(self):
        await self.publish(
            "## Quick Knowledge\nSQLite WAL 模式用于并发读写。\n",
            name="wal",
            title="SQLite WAL 指南",
            review_after="2027-12-31",
        )
        self.fts.sync(self.authority)

        for mode in ("raise", "nan", "wrong_dim", "zero"):
            sem = SemanticVectorIndex(
                self.root / "_fts_cache" / f"broken_{mode}.sqlite3",
                self.authority.domain_id,
                _BrokenProvider(mode),
                auto_sync=True,
            )
            router = KnowledgeRouter(
                self.service,
                clock=self.clock,
                derived_fts=self.fts,
                semantic_index=sem,
                authority=self.authority,
            )
            res = await router.search("SQLite WAL 指南")
            self.assertEqual(len(res["hits"]), 1)
            self.assertIn("semantic_unavailable", res["degraded"])
            self.assertEqual(res["hits"][0]["score_method"], "derived_fts5_bm25_with_quality_heat_not_confidence")

        # 损坏的语义库文件同样安全降级到 FTS5
        corrupt_path = self.root / "_fts_cache" / "corrupt_sem.sqlite3"
        corrupt_path.parent.mkdir(parents=True, exist_ok=True)
        corrupt_path.write_bytes(b"NOT A SQLITE DB")
        sem_corrupt = SemanticVectorIndex(
            corrupt_path,
            self.authority.domain_id,
            LocalCharNgramEmbeddingProvider(dimension=32),
            auto_sync=True,
        )
        router_corrupt = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            semantic_index=sem_corrupt,
            authority=self.authority,
        )
        res_corrupt = await router_corrupt.search("SQLite WAL 指南")
        self.assertEqual(len(res_corrupt["hits"]), 1)
        self.assertIn("semantic_unavailable", res_corrupt["degraded"])

    async def test_semantic_never_bypasses_hard_refusal_or_indexes_drafts_or_sources(self):
        # 1 篇正式知识 + 1 篇未审草稿 + 1 篇 sources/ 剪藏
        await self.publish(
            "## Quick Knowledge\n发布策略要求先跑回归测试。\n",
            name="release",
            title="发布策略",
            review_after="2027-12-31",
        )
        (self.root / "inbox/src_clip.md").write_bytes(
            document(
                note() | {"embed": False, "title": "外部灰度剪藏", "type": "source", "review_after": "2027-12-31"},
                "## Quick Knowledge\n外部剪藏提到灰度切流细节。\n",
            ).encode("utf-8")
        )
        src_cand = self.authority.prepare("inbox/src_clip.md", "sources/src_clip.md", normalizer=lambda _r: None)
        async def _noop():
            pass
        await self.authority.approve(src_cand["candidate_id"], src_cand["sha256"], indexer=_noop, backend=self.backend)
        (self.root / "inbox/unapproved.md").write_bytes(
            document(
                note() | {"embed": False, "title": "未审草稿", "review_after": "2027-12-31"},
                "## Quick Knowledge\n未审草稿包含数据库 wal 内容。\n",
            ).encode("utf-8")
        )

        self.fts.sync(self.authority)
        sem = SemanticVectorIndex(self.sem_path, self.authority.domain_id, _SynonymLocalProvider(), auto_sync=True)
        sync_info = sem.sync(self.authority)
        # 仅索引已批准的正式 knowledge（排除 sources/ 剪藏和 inbox/ 未审草稿）
        # 注：asyncSetUp 自带 1 篇 wiki/seed.md + 本用例 1 篇 wiki/release.md = 2 篇
        self.assertEqual(sync_info["indexed_notes"], 2)

        router = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            semantic_index=sem,
            authority=self.authority,
        )
        # 库外生字（alien_chars）硬拒答绝不被语义槽位绕过
        alien_res = await router.search("魑魅魍魉")
        self.assertEqual(alien_res["hits"], [])
        self.assertEqual(alien_res["refusal_reason"], "alien_chars")

    # ---------- 2. 正向闭环（同义召回、增量同步、撤权即时失效、只读状态检查） ----------

    async def test_synonym_rescue_incremental_sync_and_immediate_revocation(self):
        published = await self.publish(
            "## Quick Knowledge\n发布策略要求每步保留回滚锚点。\n",
            name="rollout",
            title="发布策略",
            review_after="2027-12-31",
        )
        self.fts.sync(self.authority)
        sem = SemanticVectorIndex(self.sem_path, self.authority.domain_id, _SynonymLocalProvider(), auto_sync=True)
        s1 = sem.sync(self.authority)
        self.assertGreaterEqual(s1["newly_embedded"], 1)
        # 二次无变更同步为增量零重算
        s2 = sem.sync(self.authority)
        self.assertEqual(s2["newly_embedded"], 0)

        # 只读状态检查
        info = inspect_semantic_readonly(self.sem_path, self.authority.domain_id, s2["commit_stamp_sha256"])
        self.assertTrue(info["enabled"])
        self.assertTrue(info["synced"])
        self.assertEqual(info["provider_id"], "synonym_stub")

        # 1) 纯 FTS5 对词面未重叠的“灰度切流”无法命中（先发布另一篇含“灰度/切流”单字的文档，避免触发库外生字硬拒答）
        await self.publish(
            "## Quick Knowledge\n背景说明：灰色调色板与度量和切换流水线。\n",
            name="vocab_filler",
            title="背景说明",
            review_after="2027-12-31",
        )
        self.fts.sync(self.authority)
        sem.sync(self.authority)
        router_fts_only = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            authority=self.authority,
        )
        fts_only_res = await router_fts_only.search("灰度切流")
        self.assertEqual(fts_only_res["hits"], [])

        # 2) 启用语义槽位后，成功救援同义文档（rollout）并标注 hybrid_fts5_semantic
        router_hybrid = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            semantic_index=sem,
            authority=self.authority,
        )
        res = await router_hybrid.search("灰度切流")
        self.assertGreaterEqual(len(res["hits"]), 1)
        self.assertEqual(res["hits"][0]["id"], published["id"])
        self.assertEqual(res["hits"][0]["score_method"], "hybrid_fts5_semantic_with_quality_heat_not_confidence")

        # 3) 撤权后立即失效，语义索引自动同步剔除
        self.authority.revoke(published["id"], expected_revision=1)
        after_revoke = await router_hybrid.search("灰度切流")
        self.assertNotIn(published["id"], [h["id"] for h in after_revoke["hits"]])


if __name__ == "__main__":
    unittest.main()
