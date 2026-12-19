"""个人工作台一键初始化与四问过滤器 Skill 孵化测试（KCE-P05）。"""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from kce_core.deployment import load_deployment
from kce_core.errors import KCEError
from kce_core.personal_governance import append_personal_clue
from kce_core.personal_workspace import REPO_ROOT, init_personal_workspace
from kce_core.skill_incubator import (
    evaluate_four_question_filter,
    propose_personal_skill,
    suggest_skill_candidates,
)


class PersonalIterationTests(unittest.TestCase):
    def setUp(self):
        # 放到系统临时目录（独立于 BrainDock 源码仓库之外）
        self.temp = tempfile.TemporaryDirectory(prefix="braindock_p05_")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / "my-braindock"

    # ---------- 1. 安全与负向场景（先测） ----------

    def test_init_refuses_inside_source_repo_conflict_and_invalid_args(self):
        with self.assertRaises(KCEError) as ctx:
            init_personal_workspace(REPO_ROOT / "runtime" / "forbidden_personal_ws")
        self.assertEqual(ctx.exception.code, "FORBIDDEN")

        with self.assertRaises(KCEError) as ctx:
            init_personal_workspace(self.base, harness="unknown_app")
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        # 首次初始化成功，二次初始化必须 CONFLICT 拒绝覆盖
        init_personal_workspace(self.base)
        with self.assertRaises(KCEError) as ctx:
            init_personal_workspace(self.base)
        self.assertEqual(ctx.exception.code, "CONFLICT")

    def test_four_question_filter_and_skill_propose_reject_weak_or_secret_proposals(self):
        # 仅满足 2/4 项 -> keep_as_wiki_note，拒绝生成 Skill
        weak = evaluate_four_question_filter(dict(
            repeated_3x=True,
            strong_personal_preference=True,
            cross_project_reuse=False,
            verifiable_dod=False,
        ))
        self.assertFalse(weak["eligible"])
        self.assertEqual(weak["recommendation"], "keep_as_wiki_note")

        init_personal_workspace(self.base)
        cap_root = self.base / "capabilities"

        with self.assertRaises(KCEError) as ctx:
            propose_personal_skill(
                cap_root,
                skill_id="too-weak-skill",
                title="不够格的技能",
                when_to_use="偶尔用一次",
                steps=["步骤一"],
                verification="肉眼检查",
                rollback="撤回修改",
                source_refs=["inbox/notes/2026-12-19.md"],
                criteria=dict(
                    repeated_3x=True,
                    strong_personal_preference=True,
                    cross_project_reuse=False,
                    verifiable_dod=False,
                ),
            )
        self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")

        # 含秘密形状 -> FORBIDDEN
        with self.assertRaises(KCEError) as ctx:
            propose_personal_skill(
                cap_root,
                skill_id="secret-skill",
                title="含秘密技能",
                when_to_use="部署时",
                steps=["注入 sk-proj-1234567890abcdefghijklmnop"],
                verification="跑测试",
                rollback="git checkout",
                source_refs=["inbox/notes/2026-12-19.md"],
                criteria=dict(
                    repeated_3x=True,
                    strong_personal_preference=True,
                    cross_project_reuse=True,
                    verifiable_dod=True,
                ),
            )
        self.assertEqual(ctx.exception.code, "FORBIDDEN")

    # ---------- 2. 正向个人迭代闭环（init -> 沉淀重复线索 -> 发现候选 -> 过四问过滤器孵化草稿） ----------

    def test_personal_iteration_init_clue_candidates_and_skill_graduation(self):
        info = init_personal_workspace(self.base, domain_id="personal", harness="codex", governance_mode="draft_visible")
        self.assertEqual(len(info["seed_skills"]), 3)
        self.assertIn("braindock", info["mcp_snippet"]["mcpServers"])
        self.assertIn("braindock-hook.py", info["hook_snippet"]["command"])
        gitignore = (self.base / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("runtime/", gitignore)
        self.assertIn(".obsidian/workspace*.json", gitignore)
        self.assertIn("eol=lf", (self.base / ".gitattributes").read_text(encoding="utf-8"))

        # 初始化后的配置直接通过 deployment 校验
        deployment = load_deployment(Path(info["config"]))
        self.assertEqual(deployment.domain_id, "personal")

        # 连续 3 次记录同类数据库迁移踩坑线索
        clock = lambda: datetime(2026, 12, 19, 14, 0, 0, tzinfo=timezone.utc)
        for idx in range(3):
            append_personal_clue(
                deployment.knowledge_root,
                deployment.domain_id,
                f"第 {idx + 1} 次提醒：数据库迁移前必须先跑 WAL 备份和回滚演练。",
                kind="correction",
                source="codex",
                clock=clock,
            )

        # 候选发现识别出高频主题（>=3 次）
        cands = suggest_skill_candidates(
            deployment.knowledge_root,
            deployment.runtime_root,
            deployment.domain_id,
            min_occurrences=3,
        )
        topics = [c["topic"] for c in cands["clue_candidates"]]
        self.assertTrue(any(t in topics for t in ("数据", "迁移", "回滚", "备份")))

        # 通过四问过滤器（4/4）孵化为个人 Skill 草稿（status: draft，不自动激活）
        proposal = propose_personal_skill(
            deployment.capability_root,
            skill_id="sqlite-safe-migration",
            title="SQLite 安全迁移检查单",
            when_to_use="执行任何 SQLite Schema 变更或迁移脚本前",
            steps=["检查 WAL 模式并备份当前库", "在临时副本跑迁移与负向测试", "验证回滚脚本可用后再应用"],
            verification="运行离线迁移单测退出码 0 且数据行数与哈希一致",
            rollback="停止写入并用迁移前备份文件原子替换",
            source_refs=["inbox/notes/2026-12-19.md"],
            forbidden=["禁止直接修改 Basic Memory 内部数据库"],
            criteria=dict(
                repeated_3x=True,
                strong_personal_preference=True,
                cross_project_reuse=True,
                verifiable_dod=True,
            ),
            clock=clock,
        )
        self.assertEqual(proposal["status"], "draft")
        self.assertEqual(proposal["filter"]["score"], 4)
        draft_file = deployment.capability_root / proposal["relative"]
        self.assertTrue(draft_file.is_file())
        content = draft_file.read_text(encoding="utf-8")
        self.assertIn("status: draft", content)
        self.assertIn("filter_score: \"4/4\"", content)

        # 同 ID 重复孵化 -> CONFLICT
        with self.assertRaises(KCEError) as ctx:
            propose_personal_skill(
                deployment.capability_root,
                skill_id="sqlite-safe-migration",
                title="重复",
                when_to_use="测试",
                steps=["一"],
                verification="二",
                rollback="三",
                source_refs=["inbox/notes/2026-12-19.md"],
                criteria=dict(
                    repeated_3x=True,
                    strong_personal_preference=True,
                    cross_project_reuse=True,
                    verifiable_dod=True,
                ),
            )
        self.assertEqual(ctx.exception.code, "CONFLICT")


if __name__ == "__main__":
    unittest.main()
