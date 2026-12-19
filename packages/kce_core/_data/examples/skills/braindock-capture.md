# Skill: braindock-capture（线索与草稿分层沉淀）

**定位**：BrainDock 最小种子 Skill（声明式薄 Skill）。

## 什么时候用
- 用户明确纠正了你的做法（“以后一律……”、“不要再……”）。
- 会话中拍板了可复用的架构决定或排查出一个值得长期记住的隐蔽坑。

## 推荐原子能力组合
1. **轻量碎片 / 当日备忘 / 纠偏线索 → 调 `kb_clue(text=..., kind="decision"|"correction"|"note")`**
   - 用一句话写清核心结论（≤500 字、单行纯文本），不记流水账，不照抄外部网页大段原文。
2. **结构化长期规则 / Wiki 修订建议 → 调 `kb_capture(content=...)`**
   - 按 `Quick Knowledge` / `Detailed Wiki` / `Evidence` / `Related` 分层编写草稿，附完整 `sources`，等待用户通过 `batch-review` 批量审核转正。

## 禁区与验收
- **严禁写入任何密钥、Token、密码、私密凭证或完整业务代码片段**（底层网关也会拦截）。
- 绝不尝试直接修改正式 `wiki/` 或 `principles/` 目录；草稿生成后明确告知用户草稿路径与核心变更点。
