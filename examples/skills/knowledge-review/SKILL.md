---
name: knowledge-review
version: '0.1.0'
description: 整理知识草稿的人工审核清单；不执行审核或发布。
---

# Knowledge Review（合成示例，未发布）

## 输入
用户提供的草稿、来源、适用范围、有效期和变更背景。

## 步骤
1. 缺少草稿或来源时，列出缺项并暂停判断。
2. 按事实可追溯性、范围清晰度、时效、冲突、敏感信息和撤销条件整理人工审核问题。
3. 未审或过期内容保持未审状态。此 Skill 只输出清单；不调用 reviewer、PublicationAuthority、CLI、MCP 或发布接口。
4. 由有权限的人独立审核和发布。模型不能批准或发布知识。

## 输出与失败处理
输出 review_checklist、evidence_gaps 和 human_decision_required。权限不明、证据冲突或内容过期时标记待处理，不给通过结论。

## 估算成本
instruction_tokens: 360（估算）；estimated_tool_calls: 0（估算）。不承诺节省 Token。