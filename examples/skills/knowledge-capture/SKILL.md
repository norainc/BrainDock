---
name: knowledge-capture
version: '0.1.0'
description: 将用户给定事实整理为待审知识草稿建议；当前无对外写入入口。
---

# Knowledge Capture（合成示例，未发布）

## 输入
用户提供的事实、来源说明、适用范围、作者确认和有效期。不得收集未授权或敏感资料。

## 步骤
1. 核查事实、来源、范围或有效期是否缺失。缺少时标出待补项，不补造事实。
2. 检查调用环境是否明确提供受支持的草稿提交入口。当前样例没有 capture CLI 或 MCP 入口；未提供入口时返回“未支持”。
3. 只生成供用户复核的草稿文本和元数据建议。不得写文件、调用数据库、网络、Git 或虚构提交命令。
4. 标明内容未经审核，不得发布或表述为权威事实。

## 输出与失败处理
输出 draft_proposal、source_notes、missing_fields 和 review_needed。来源不明、权限不足、内容过期或冲突时标记并停止，不擅自合并。

## 估算成本
instruction_tokens: 380（估算）；estimated_tool_calls: 0（估算）。不承诺节省 Token。