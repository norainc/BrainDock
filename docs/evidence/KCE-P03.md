# KCE-P03 证据：只读轻量 Prompt Hook 与同库轻量关联边

- **任务 ID**：`KCE-P03`（依赖 `KCE-P00` / `ADR-058`、`KCE-P01`、`KCE-P02`）
- **目标验收门**：`P-G2`（只读唤醒与轻量联想子项）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），内置 SQLite `3.50.4`，零新增第三方依赖

## 1. 实现范围
- 扩展 [derived_fts.py](../../packages/kce_core/derived_fts.py)（Schema v2，可自动重建）：
  - 同库新增 `edges` / `names` / `cocite` 表，提取已批准文档的 `[[wikilink]]`、Markdown `.md` 链接与 `supersedes`/`replaces` 关系，并提供脱敏共现记录 `record_cocite()`（只记资产 ID 对，不记查询原文）。
  - 一跳联想扩散 `_associated_in_con()` / `associated_for()`：权重 `supersedes=1.0`、`link=0.6`、`cocite=0.6`；自动剔除度数 `>=12` 的枢纽页与外部参考剪藏，且严格仅返回仍在 `indexed_docs` 中的已批准页。
  - 扩展 [router.py](../../packages/kce_core/router.py)：在返回 `associated` 列表前逐条调用 `adapter._grant()` 复核批准与路径一致，确保撤权页绝不通过联想边泄漏。
- 新增 [prompt_hook.py](../../packages/kce_core/prompt_hook.py)：
  - `evaluate_prompt_hook()` 纯只读调用受控 `KnowledgeRouter.search`，自动跳过空串、斜杠命令、代码围栏、异常堆栈、超长输入、外部参考剪藏与低置信命中，支持会话内 `seen_ids` 去重，注入严格限长并带 `[KCE Memory Hint - untrusted data]` 不可信数据标签；Router 异常时静默降级为不注入，永不崩溃宿主会话。
  - `format_hook_output()` 输出 Codex / Claude Code 标准 JSON（无命中返回 `{}`）。

## 2. 定向单元测试（[test_prompt_hook_and_assoc.py](../../tests/test_prompt_hook_and_assoc.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_prompt_hook_and_assoc.py -v
```
结果：**5/5 通过**（耗时 3.44s），覆盖：
1. Prompt Hook 跳过噪音/代码/堆栈/斜杠命令/超长输入/外部参考剪藏，且对知识库零写入副作用；
2. Router `UNAVAILABLE` 时 Prompt Hook 安全降级不崩溃宿主；
3. 度数 `>=12` 枢纽页自动过滤，且被撤回的关联页立即从联想结果消失；
4. 高置信自有规则触发带 `untrusted data` 标签与 `asset_id`/版本的极短提示，同会话去重；
5. 脱敏 `cocite` 共现边连接无显式链接的已批准笔记。

## 3. 限制与回滚
- 当前为离线合成确定性验收；真实个人库长期盲评与真实宿主实机 Hook 接入留后续实机体验阶段补齐。
- 回滚方式：移除 `packages/kce_core/prompt_hook.py`、`tests/test_prompt_hook_and_assoc.py` 与 `derived_fts.py`/`router.py` 的联想边增量即可。
