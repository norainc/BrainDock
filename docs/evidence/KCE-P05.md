# KCE-P05 证据：个人工作台一键初始化与四问过滤器 Skill 孵化闭环

- **任务 ID**：`KCE-P05`（基于 `ADR-058`、`KCE-P01`–`KCE-P04`）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），零新增第三方依赖

## 1. 交付范围
- 新增 [personal_workspace.py](../../packages/kce_core/personal_workspace.py)（`init_personal_workspace`）并在 [cli.py](../../packages/kce_core/cli.py) 开放 `braindock init --dir <PATH> [--domain personal] [--harness codex|claude|deepseek|cursor] [--governance-mode strict|draft_visible]`：
  - 严格拒绝在 BrainDock 源码仓库内部初始化（`FORBIDDEN`）或覆盖已有个人工作台（`CONFLICT`），确保升级程序源码绝不覆盖用户个人知识与 Skill。
  - 一键建齐 `knowledge/`、`capabilities/{drafts,seed-skills}/`、`runtime/`、部署配置 `personal.yaml`、7 工具白名单 `personal.harness.json`、批准权威、派生 FTS5 与 `observatory.sqlite3`，复制 3 个声明式种子 Skill 并输出即贴即用的 MCP 与 Hook 配置片段。
- 新增 [skill_incubator.py](../../packages/kce_core/skill_incubator.py) 并在 [cli.py](../../packages/kce_core/cli.py) 开放 `braindock skill candidates` 与 `braindock skill propose`：
  - `evaluate_four_question_filter`：严格校验 `repeated_3x`、`strong_personal_preference`、`cross_project_reuse`、`verifiable_dod` 四项布尔值，**未满 3/4 项拒绝孵化并明确建议留在 Wiki 笔记**。
  - `suggest_skill_candidates`：扫描 `inbox/notes/*.md` 重复 L1 线索与同域 `observatory.sqlite3` 高频命中资产（≥3 次），提示值得升级为个人 Skill 的主题。
  - `propose_personal_skill`：拦截秘密形状与重复覆盖，在 `capabilities/drafts/<skill_id>.md` 生成 `status: draft` 声明式个人 Skill 草稿（含步骤、DoD 验收、回滚方法、禁区与来源），绝不自动激活。

## 2. 定向测试（[test_personal_iteration.py](../../tests/test_personal_iteration.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_personal_iteration.py -v
```
结果：**3/3 通过**（耗时 0.39s），覆盖：源码仓内初始化拒绝、二次初始化 `CONFLICT`、四问过滤器 `<3/4` 拒绝、含秘密提案 `FORBIDDEN`、重复 Skill ID `CONFLICT`，以及 `init -> 3 次重复线索 -> 候选识别 -> 过四问过滤器孵化 draft Skill` 完整个人迭代闭环。
