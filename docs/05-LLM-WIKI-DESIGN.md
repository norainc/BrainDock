# 05 · Personal LLM Wiki

## 目标
在入库/更新时预计算综合知识，查询时复用，而不是每次重新搜索和综合源材料。Wiki 是派生但经审核发布的知识资产；原始资料与 Wiki 分开保留，证据不被总结替换。

## 页面结构
单 Markdown（避免分文件重复）：frontmatter 发现层（50–150 tokens 估算）；`## Quick Knowledge` 核心结论（200–500）；`## Detailed Wiki` 原理、案例与边界（1,000–3,000）；`## Evidence` 原始来源与版本、原文定位；`## Related` 关联知识。长度为软预算；按实际 tokenizer 统计或标注估计。全文过长可拆专题索引与子页面，保留 stable id。

## 编译管线
1. capture 收集授权资料，写 inbox，校验元数据/敏感性；保留来源 ID 和 revision/hash。
2. 规范化与候选去重（内容 hash、标题、相似度；相似不自动合并）。
3. distill 生成原子知识与主题 Wiki 草稿，标明推断、证据、冲突、适用边界。
4. 审核差异、引用完整性、是否重复，批准后发布新版；原文、旧版本可追溯。
5. 更新章节索引/热度视图；来源变化时标记 dependent stale，安排复审，不自动覆盖正式版本。

## 在线读取
Router 优先返回 summary/quick；不满足问题时读 detail，关键事实验证读 evidence。按 section 返回 ID、revision、hash、来源、status、confidence、tokens_estimate 和截断标记。禁止直接把不相关的热门摘要注入上下文。无 Wiki 时回退原始来源或明确知识不足；外网查询需域策略允许。

## 更新触发
新来源、变更、持续检索缺口、热门页面过长触发候选任务；每日按需、每周完整性检查。草稿生成可调用 Harness/审批后的模型，默认不在检索同步路径调用模型。任务幂等键 `(topic, source_revision_set, compiler_version)`；输出 draft 与差异，不直接发布。失败保留已审版本并标 stale，不丢原始材料。

## 验收
A05：同一主题只读 quick 能回答简单任务，复杂问题按需深入且能回溯来源；草稿/弃用条目不出现在正式查询；更新后旧摘要不可伪装成最新。A06：与基线比较检索质量，不因预计算损失证据。

## KCE-008 内部服务子集（ADR-031）

`WikiService(adapter)` 复用已审 KnowledgeAdapter，先核完整原文、实际 BM 内容、批准版本及来源，再从正文提取章节，返回前调用 `revalidate`。`read(id, section=quick, revision=None, max_tokens=1500)` 支持 quick/detail/evidence/full；精确匹配二级 ATX 标题，忽略 backtick/tilde 围栏内标题，拒绝重复目标和未闭合围栏。缺少或空章节回退已审全文正文，`section=full/fallback_reason=section_missing`；未审/撤回/原文变化不回退绕过。

结果保留 id、revision、完整原文 checksum、access_epoch、sources、status、confidence；section_checksum 单独绑定实际返回片段。预算仅针对 content，以 UTF-8 字节数作保守单位并标注 `budget_method=utf8_bytes_upper_bound/budget_scope=content`；不是实测模型 tokenizer，不能作为所有模型的精确 Token 数或收益。超预算拒绝，不截断证据；上限 16000、默认 1500。这里仍读取/核验完整 BM 原文，未降低 BM 内部 IO 或创建章节索引。

`capture(relative, metadata, content=..., source_refs=...)` 与 `distill(relative, metadata, quick=..., detail=..., source_refs=...)` 只组装调用者提供的文字，不调用模型。当前要求 1–32 个同域已审来源，固定 id/revision/checksum；sources 和 derived_from 版本由服务生成，Evidence 保存 JSON 行，原始外部资料仍用 KCE-005 draft 入口另审。metadata 仍需 draft/revision=1、独立 ID，不接受覆盖来源关系。受限来源 scope 不变、sensitivity 不降；发布者仍需审查许可、正确性、冲突和其他敏感内容。

写前/写后复核来源；来源中途失效即失败，已落盘草稿保留为未审现场，不删除、不重试、不自动批准。BM 格式的 frontmatter 空行在提交前确定，正式字节仍严格校验。当前内部 API 未开放 CLI/MCP/模型执行入口，Router/fallback 检索质量留 KCE-009；不将本轮子项升级为完整 A05 或效率认证。见 [报告](evidence/KCE-008.md)。
