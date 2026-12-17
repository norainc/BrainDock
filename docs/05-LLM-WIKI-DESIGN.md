# 05 · Personal LLM Wiki

## 目标
在入库或更新时预计算综合知识，查询时复用。Wiki 来自经审核发布的 Markdown，原始资料单独保留。查询可以先读简要结论，再按需核对原始证据。

## 页面结构
单 Markdown（避免分文件重复）：frontmatter 发现层（50–150 tokens 估算）；`## Quick Knowledge` 核心结论（200–500）；`## Detailed Wiki` 原理、案例与边界（1,000–3,000）；`## Evidence` 原始来源与版本、原文定位；`## Related` 关联知识。长度为软预算；按实际 tokenizer 统计或标注估计。全文过长可拆专题索引与子页面，保留 stable id。

## 编译管线
1. capture 收集授权资料，写 inbox，校验元数据/敏感性；保留来源 ID 和 revision/hash。
2. 规范化与候选去重（内容 hash、标题、相似度；相似不自动合并）。
3. distill 生成原子知识与主题 Wiki 草稿，标明推断、证据、冲突、适用边界。
4. 审核差异、引用完整性、冲突和重复项，批准后进入发布流程。原文和历史版本可追溯。
5. 将同一批已审正文编译成可重建的读取数据，核验后随批准状态一起激活。派生数据编译和读取方案由 [ADR-051](19-ADR.md) 定义。

## 发布时预编译（ADR-051，拟实施）

- 每条读取记录绑定知识域、发布版本、知识 ID、正文 revision/checksum、access_epoch、固定的来源 ID/revision/checksum 及编译器版本。保存已审 Quick 片段及其 checksum、Detail/Evidence 定位，以及从**完整已审正文和标题**提取的排序词项。记录词项出现的章节，供判断是否需要深读。查询继续使用现行相关性、审查状态、过期规则与实时热度。Quick 片段缺失时记下原因，供读取时进入已审全文回退。
- 在受保护的发布或同步边界完成路径、审核、来源和哈希检查，生成派生记录后再次确认输入版本。只有批准状态与派生记录均就绪，才原子切换发布版本。Knowledge Git 和既有发布权威保有原文与批准状态，派生数据可以由已审内容重建。
- 撤权、删除或来源变更必须同步使旧投影及受影响的依赖失效。复审可以稍后完成，查询从失效生效起即拒绝旧结论。发布失败时，旧版本只有在授权和来源仍有效的情况下才可继续读取。监视器和周期检查可用于发现更新及安排重建。

## 在线读取

- **优先读取。** Router 继续从受控 Basic Memory 候选集合取候选，在受保护部署上按本次请求固定的发布版本查已审记录和预编译词项。默认提供经过校验的 Quick 和来源引用。返回前重新确认当前版本、授权、候选和所引用来源仍有效。版本发生变化时拒绝此次旧结果。
- **按需深读。** Harness 或用户可明确请求 Detail/Evidence。KCE 用确定性信号触发或提示补读，包括章节缺失、命中词项仅存在于较深章节，以及已审记录标明或调用者显式要求核对的冲突与证据缺口。Harness 可根据问题决定 Quick 是否足以作答。补读限定于请求需要的章节和来源，并计入现有条目和输出预算。Quick 缺失时保留已审全文回退。证据仍不足时，明确返回缺口，供调用者澄清或弃答。授权失效或来源撤权时拒绝相应内容。
- **共用入口规则。** CLI、MCP 和各 Harness 通过同一 KCE 读取服务执行授权、版本和预算规则，并沿用现有 `id`、`revision`、`checksum`、`section_checksum`、来源和降级信息。Harness 负责调用和展示。任务与交接状态由 [AWR](12-AWR-INTEGRATION.md) 管理。

## 更新触发
新来源、变更、持续检索缺口、热门页面过长触发候选任务；每日按需、每周完整性检查。草稿生成可调用 Harness/审批后的模型，默认不在检索同步路径调用模型。任务幂等键 `(topic, source_revision_set, compiler_version)`；输出 draft 与差异，不直接发布。失败保留已审版本并标 stale，不丢原始材料。

## 验收

- **A05/A11。** 验证 Quick 命中、仅能从 Detail 找到的线索、缺章节全文回退、有冲突或证据不足时的处理。验证发布中断、正文或来源变更、并发撤权、异常路径及跨域拒绝，并核对 CLI/MCP 的读取语义一致。
- **A06。** 用正式冻结的 1,000 篇笔记和 33 道任务跑三轮。按批准校验、BM 搜索和候选处理分段对照，记录快路占比与回退原因，既有排序、质量和 p95 标准沿用 [验收标准](17-ACCEPTANCE-CRITERIA.md)。
- **A12。** 在同一批任务上分别实测全量与按需方式的模型可见知识和工具 Token，记录端到端时延及质量。派生文件字节数和章节缩短量仅作诊断。

## KCE-008 内部服务子集（ADR-031）

`WikiService(adapter)` 复用已审 KnowledgeAdapter，先核完整原文、实际 BM 内容、批准版本及来源，再从正文提取章节，返回前调用 `revalidate`。`read(id, section=quick, revision=None, max_tokens=1500)` 支持 quick/detail/evidence/full；精确匹配二级 ATX 标题，忽略 backtick/tilde 围栏内标题，拒绝重复目标和未闭合围栏。缺少或空章节回退已审全文正文，`section=full/fallback_reason=section_missing`；未审/撤回/原文变化不回退绕过。

结果保留 id、revision、完整原文 checksum、access_epoch、sources、status、confidence；section_checksum 单独绑定实际返回片段。预算仅针对 content，以 UTF-8 字节数作保守单位并标注 `budget_method=utf8_bytes_upper_bound/budget_scope=content`；不是实测模型 tokenizer，不能作为所有模型的精确 Token 数或收益。超预算拒绝，不截断证据；上限 16000、默认 1500。这里仍读取/核验完整 BM 原文，未降低 BM 内部 IO 或创建章节索引。

`capture(relative, metadata, content=..., source_refs=...)` 与 `distill(relative, metadata, quick=..., detail=..., source_refs=...)` 只组装调用者提供的文字，不调用模型。当前要求 1–32 个同域已审来源，固定 id/revision/checksum；sources 和 derived_from 版本由服务生成，Evidence 保存 JSON 行，原始外部资料仍用 KCE-005 draft 入口另审。metadata 仍需 draft/revision=1、独立 ID，不接受覆盖来源关系。受限来源 scope 不变、sensitivity 不降；发布者仍需审查许可、正确性、冲突和其他敏感内容。

写前/写后复核来源；来源中途失效即失败，已落盘草稿保留为未审现场，不删除、不重试、不自动批准。BM 格式的 frontmatter 空行在提交前确定，正式字节仍严格校验。当前内部 API 未开放 CLI/MCP/模型执行入口，Router/fallback 检索质量留 KCE-009；不将本轮子项升级为完整 A05 或效率认证。见 [报告](evidence/KCE-008.md)。
