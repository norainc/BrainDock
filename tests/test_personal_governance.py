"""个人分层写入治理测试（KCE-P02 / ADR-058）：先测安全负向，再测个人全闭环。"""
from datetime import datetime, timezone
import unittest

import test_wiki as fixture
from test_basic_memory import document
from test_foundation import note
from kce_core.derived_fts import DerivedFTSIndex
from kce_core.errors import KCEError
from kce_core.personal_governance import (
    append_personal_clue,
    contains_secret_shape,
    review_draft_batch,
    scan_pending_drafts,
)
from kce_core.router import KnowledgeRouter


class PersonalGovernanceTests(unittest.IsolatedAsyncioTestCase):
    publish = fixture.WikiTests.publish
    reject = fixture.WikiTests.reject

    async def asyncSetUp(self):
        await fixture.WikiTests.asyncSetUp(self)
        seed_inbox = self.root / "inbox" / "seed.md"
        if seed_inbox.exists():
            seed_inbox.unlink()
        self.db_path = self.root / "_fts_cache" / "personal_gov_fts.sqlite3"
        self.fts = DerivedFTSIndex(self.db_path, self.authority.domain_id, auto_sync=True)
        self.clock = lambda: datetime(2026, 12, 19, 10, 30, 0, tzinfo=timezone.utc)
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

    async def test_l1_clue_rejects_secrets_injection_and_oversize(self):
        secret_samples = [
            "记住我的密钥 sk-proj-1234567890abcdefghijklmnop",
            "AWS key AKIAIOSFODNN7EXAMPLE",
            "github token ghp_1234567890abcdefghijklmnop",
            "header Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
            "db password=SuperSecretPassword123",
            "-----BEGIN RSA PRIVATE KEY-----",
        ]
        for sample in secret_samples:
            self.assertIsNotNone(contains_secret_shape(sample))
            with self.assertRaises(KCEError) as ctx:
                append_personal_clue(self.root, self.authority.domain_id, sample, clock=self.clock)
            self.assertEqual(ctx.exception.code, "FORBIDDEN")

        for bad_text in ("", "   ", "a" * 501, "第一行\n第二行", "---\nstatus: reviewed\n---"):
            with self.assertRaises(KCEError) as ctx:
                append_personal_clue(self.root, self.authority.domain_id, bad_text, clock=self.clock)
            self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        with self.assertRaises(KCEError) as ctx:
            append_personal_clue(self.root, self.authority.domain_id, "合法线索", kind="publish", clock=self.clock)
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

    async def test_l1_clue_never_pollutes_l2_drafts_or_formal_fts_search(self):
        res = append_personal_clue(
            self.root,
            self.authority.domain_id,
            "临时线索：包含唯一测试暗语 nebula_clue_only_991。",
            kind="decision",
            source="codex",
            clock=self.clock,
        )
        self.assertEqual(res["relative"], "inbox/notes/2026-12-19.md")
        self.assertEqual(res["layer"], "L1_clue")
        self.assertFalse(res["formal_indexed"])

        # L1 线索绝不出现在 L2 待审核草稿列表中
        pending = scan_pending_drafts(self.root, self.authority)
        self.assertEqual(pending, [])

        # L1 线索绝不被派生 FTS5 索引或被正式检索命中
        self.fts.sync(self.authority)
        search_res = await self.router.search("nebula_clue_only_991")
        self.assertEqual(search_res["hits"], [])
        self.assertEqual(search_res["reason"], "no_match")

    async def test_batch_review_blocks_path_escape_l1_paths_and_secret_drafts(self):
        for forbidden_rel in ("wiki/seed.md", "../outside.md", "inbox/notes/2026-12-19.md"):
            await self.reject(
                "FORBIDDEN",
                review_draft_batch(
                    self.authority,
                    decisions={forbidden_rel: "approve"},
                    backend=self.backend,
                    derived_fts=self.fts,
                ),
            )

        # 含秘密形状的 L2 草稿在扫描时标 secret_blocked，批准时直接拒绝
        secret_rel = self._write_draft(
            "leak_draft",
            "## Quick Knowledge\n请保存密码 api_key=VerySecretTokenValue12345。\n",
            title="含秘密草稿",
        )
        pending = scan_pending_drafts(self.root, self.authority)
        self.assertEqual(len(pending), 1)
        self.assertTrue(pending[0]["secret_blocked"])
        self.assertFalse(pending[0]["valid"])

        await self.reject(
            "FORBIDDEN",
            review_draft_batch(
                self.authority,
                decisions={secret_rel: "approve"},
                backend=self.backend,
                derived_fts=self.fts,
            ),
        )
        self.assertFalse((self.root / "wiki/leak_draft.md").exists())

    # ---------- 2. 正向个人全闭环（L1 线索 -> L2 批量审核 -> FTS5 命中 -> 撤权失效） ----------

    async def test_personal_end_to_end_batch_approve_reject_skip_and_revoke(self):
        # 1) 写两条 L1 线索
        c1 = append_personal_clue(self.root, self.authority.domain_id, "决定：个人库默认启用派生 FTS5。", kind="decision", clock=self.clock)
        c2 = append_personal_clue(self.root, self.authority.domain_id, "纠正：不要把剪藏原文移走。", kind="correction", clock=self.clock)
        self.assertEqual(c1["line_count"], 1)
        self.assertEqual(c2["line_count"], 2)

        # 2) 写三份 L2 草稿（1 份待批准、1 份待拒绝、1 份跳过）
        approve_rel = self._write_draft(
            "fts_rule",
            "## Quick Knowledge\n个人单域默认启用派生 SQLite FTS5 与双字消噪。\n",
            title="个人检索规范",
            review_after="2027-12-31",
        )
        reject_rel = self._write_draft(
            "bad_idea",
            "## Quick Knowledge\n未经验证的临时想法。\n",
            title="待丢弃想法",
            review_after="2027-12-31",
        )
        skip_rel = self._write_draft(
            "later_idea",
            "## Quick Knowledge\n稍后再看的草稿。\n",
            title="稍后审核",
            review_after="2027-12-31",
        )

        pending = scan_pending_drafts(self.root, self.authority, include_diff=True)
        self.assertEqual({item["draft"] for item in pending}, {approve_rel, reject_rel, skip_rel})
        self.assertTrue(all(item["valid"] and item["diff"] for item in pending))

        # 3) 批量审核并自动同步派生 FTS5
        summary = await review_draft_batch(
            self.authority,
            decisions={approve_rel: "approve", reject_rel: "reject", skip_rel: "skip"},
            backend=self.backend,
            derived_fts=self.fts,
        )
        self.assertEqual(len(summary["approved"]), 1)
        self.assertEqual(len(summary["rejected"]), 1)
        self.assertEqual(len(summary["skipped"]), 1)
        self.assertTrue(summary["fts_synced"])
        self.assertFalse((self.root / reject_rel).exists())
        self.assertTrue((self.root / "inbox/rejected/bad_idea.md").is_file())
        self.assertTrue((self.root / skip_rel).is_file())

        # 4) 刚批准的规则立即可被检索命中，且撤回后立即失效
        approved_id = summary["approved"][0]["id"]
        hit_res = await self.router.search("个人检索规范")
        self.assertGreaterEqual(len(hit_res["hits"]), 1)
        self.assertEqual(hit_res["hits"][0]["id"], approved_id)

        self.authority.revoke(approved_id, expected_revision=1)
        after_revoke = await self.router.search("个人检索规范")
        self.assertEqual([h["id"] for h in after_revoke["hits"]], [])

    async def test_governance_mode_switch_strict_vs_draft_visible_with_negative_guards(self):
        # 1) 非法 governance_mode 一律拒绝
        for bad_mode in ("auto", "", None, 123):
            with self.assertRaises(KCEError) as ctx:
                KnowledgeRouter(self.service, derived_fts=self.fts, authority=self.authority, governance_mode=bad_mode)
            self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        # 准备：1 条合法 L1 线索 + 1 份合法 L2 待审草稿 + 1 份含秘密草稿 + 1 份已拒草稿
        append_personal_clue(
            self.root,
            self.authority.domain_id,
            "新决定：个人项目默认启用量子风铃告警。",
            kind="decision",
            clock=self.clock,
        )
        self._write_draft(
            "pending_chime",
            "## Quick Knowledge\n量子风铃告警必须在失败后立即通知。\n",
            title="量子风铃告警草稿",
            review_after="2027-12-31",
        )
        self._write_draft(
            "secret_chime",
            "## Quick Knowledge\n量子风铃密钥 sk-proj-9999999999999999999999999。\n",
            title="量子风铃秘密草稿",
            review_after="2027-12-31",
        )
        rejected_dir = self.root / "inbox" / "rejected"
        rejected_dir.mkdir(parents=True, exist_ok=True)
        (rejected_dir / "old_chime.md").write_text("量子风铃已拒绝草稿", encoding="utf-8")

        # 2) strict 模式（默认）：绝不返回 draft_hints，也不暴露任何未审内容
        strict_res = await self.router.search("量子风铃告警")
        self.assertEqual(strict_res["hits"], [])
        self.assertNotIn("draft_hints", strict_res)

        # 3) draft_visible 模式：正式 hits 仍为空，但 draft_hints 立刻召回 L1/L2 未审提示，且拦截秘密与已拒草稿
        visible_router = KnowledgeRouter(
            self.service,
            clock=self.clock,
            derived_fts=self.fts,
            authority=self.authority,
            governance_mode="draft_visible",
        )
        vis_res = await visible_router.search("量子风铃告警")
        self.assertEqual(vis_res["hits"], [])  # 绝不混入正式 hits
        self.assertEqual(vis_res["reason"], "no_match")
        hints = vis_res.get("draft_hints", [])
        self.assertEqual(len(hints), 2)
        self.assertTrue(all(h["trust"] == "unreviewed_draft" for h in hints))
        self.assertEqual({h["layer"] for h in hints}, {"L1_clue", "L2_draft"})
        rels = {h["relative"] for h in hints}
        self.assertNotIn("inbox/secret_chime.md", rels)
        self.assertNotIn("inbox/rejected/old_chime.md", rels)


if __name__ == "__main__":
    unittest.main()
