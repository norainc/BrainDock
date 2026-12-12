---
name: capability-discovery
version: '0.1.0'
description: 根据用户目标整理能力目录筛选条件；Composer 尚未实现。
---

# Capability Discovery（合成示例，未发布）

## 输入
用户目标、允许的权限、兼容性要求和限制条件。

## 步骤
1. 目标或边界不清时，询问关键缺项；不推断授权。
2. 当前 Composer 尚未实现。除非调用环境明确提供能力目录查询结果，否则返回“未支持”；不得编造命令、工具或选择结果。
3. 对用户提供的清单，只按描述、权限、依赖、版本、状态和 compatibility 字段做静态筛选。
4. draft、untested、权限超界或依赖未满足的项不得推荐为可执行能力。不得执行能力或声称省 Token。

## 输出与失败处理
输出筛选条件、候选及其状态/权限，或未支持原因。目录过期、字段缺失、权限不足时停止推荐并说明原因；不访问网络、数据库或文件。

## 估算成本
instruction_tokens: 330（估算）；estimated_tool_calls: 0（估算）。不承诺节省 Token。