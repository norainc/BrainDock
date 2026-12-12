# 06 · Knowledge Router

## 原则
统一 `search/read` 接口，不要求四次串行检索。可使用 BM 候选 + 自定义元数据/热度重排序，必要时轻量全文索引；G0 确认 BM 是否支持所需搜索/章节读取。若不支持，通过安全 Markdown reader 和独立派生 FTS 补足，不修改 BM 内部 DB。

## 查询流程
1. 从进程绑定 domain 得到 scope、权限、模型出口策略；校验 query 长度和 budget；不得从用户提供 scope 推导授权。
2. 生成候选：标题/关键词/全文或 BM 混合搜索（取 top 30，G0 校准）；合并热索引候选与全量候选，始终有全量探索槽，防止热门自强化。
3. 硬过滤：未授权、撤销、draft/deprecated/archive（默认）、无效 revision；相关性低于校准阈值排除。候选过期标记、必要时重新读取并比对 hash；重要事实必须检查来源。
4. 排序：`score=0.70*relevance+0.15*quality+0.10*heat+0.05*topic_match`（归一化 0..1，候选初始权重）。heat 不可覆盖最低相关性。Pinned 只在相关时优先；stale/conflict 下降权重或要求证据。分数未校准时使用可解释排序而非伪置信。
5. 返回 top 5 元数据及 quick（默认 1500 tokens 总预算，需校准）；按需读取章节。结果不足回退 full/BM/source 或明确 no_match；绝不越权扩大域。
6. 记录事件（候选、返回、读取分开，默认无原始 query）。观测写入失败只读降级，权限查询失败则 fail closed。

## 缓存
热视图保存 id/revision/section/heat/hash，可选有界 LRU。缓存键 `(domain, access_epoch, id, revision, section, schema_version)`。ACL/撤销/删除及更新时同步失效；读取时核对有效版本。跨设备拉取触发重建派生索引；未知索引状态返回 stale/unavailable，不直接读取未审核文件。热度无共享时各设备本地独立，不宣称全局排序一致。

## 基准
baseline = 固定版本 BM 搜索，不加热度/分层摘要；KCE 与基线同模型、同资料、同 query、同预算进行对照。30+ 问题含 hot/warm/cold、罕见、冲突、过期、无答案；报告 Recall@5、nDCG@5、有效命中、p50/p95、注入 token 和人工质量。记录冷/热缓存；测真实 tokenizer 与估计分别列。目标及阈值见 01、17。禁止用检索次数替代准确率。

## KCE-009 内部组件范围

`KnowledgeRouter(WikiService(adapter), heat=None, collector=None, clock=None)` 提供 `search(query, top_k=5, budget_tokens=1500)` 与 `read(id, **wiki_options)`。BM 1.0.0 固定 project 的 text/note/compact 搜索只留下前 30 个去重路径及 has_more，始终搜索全库；has_more 时 partial，不冒充遍历全部候选。原生 BM 正文、标题、score 不透传。候选路径经根/链接检查、解析 ID、批准路径一致检查，再完整批准 read；输出前整批 revalidate。批准服务不可用返回 UNAVAILABLE，不能当 no_match；撤回过滤，污染与错误候选标 partial，索引不可用不旁路读原文。

采用明确未校准的词项覆盖率（英文词/数字/下划线、中文单字），覆盖率≥0.5 才保留；先按覆盖率，再按 0.70 relevance+0.15 quality+0.10 heat 排序，不伪装语义置信度。保留一个纯相关性槽（相同相关性按 ID），使其不受热度挤压；不保证所有相同相关性的冷知识都被选中。未实现同义词/语义模型、topic 权重或 pin；有界 BM 窗口仍可能漏掉窗口外冷知识。review_after 已过期时默认不注入并返回 evidence_required，调用方须显式 evidence/full 读取核证，不自动解除批准或更改审查日期。

无独立热正文缓存/FTS。缺 quick 使用 Wiki 的同一已审 full 回退；无答案 reason=no_match；预算不足标 budget_exceeded/partial 并继续尝试可容纳结果，不截断证据。预算只计内容 UTF-8 字节，元数据另计，不是模型 Token。搜索内部 read 不产生用户 read 事件；显式 Router.read 仍沿原有 read 观测。真实 BM 检索 Eval 与权限小夹具分别见 [KCE-009](evidence/KCE-009.md)，不将合成排名测试升级为完整 A06/A12。
