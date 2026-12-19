# Skill: braindock-distill（将 L1 线索整理为 L2 Wiki 草稿）

**定位**：BrainDock 最小种子 Skill（声明式薄 Skill）。

## 什么时候用
- 用户要求“整理一下这周记的线索 / 把零散笔记沉淀成正式规则”。

## 推荐原子能力组合
1. 先用 `kb_search` 检查现有正式知识库中是否已有同主题规范（避免重复立页或与旧规则冲突）。
2. 读取用户指定的 `inbox/notes/YYYY-MM-DD.md` 线索条目，按主题去重归类，过滤掉一次性琐事。
3. 对确实值得长期保留的主题，调用 `kb_capture` 生成规范的 L2 草稿（包含 `Quick Knowledge` 精炼结论、`Detailed Wiki` 细节边界、`Evidence` 来源线索日期与路径、`Related` 关联页 `[[wikilink]]`）。
4. 汇总本次生成的草稿清单，提醒用户运行 `python -I scripts/kce-reviewer.py batch-review --config <ABS_CONFIG> --dry-run` 查看 diff 并一键批量确认。

## 禁区与验收
- 不自动发布、不静默覆盖旧规则页；若发现新线索与旧规则冲突，必须在草稿中显式标出新旧差异。
- 所有数字、路径、命令必须有明确来源依据，不得脑补。
