# 17 · 验收标准

状态：Pass / Fail / Blocked / Not tested。所有初始 Not tested。验收须提供命令、实际输出、版本、合成样本和证据路径。质量/效率指标为建议阈值，G0 后以 ADR 固定，禁止测试后调门槛掩盖失败。

| ID | 优先级 | 场景与通过条件 |
|---|---|---|
| A01 | P0 | 两个合成域初始化，schema 错误/重复 ID/路径越界拒绝；相同 schema 独立目录/凭证/索引 |
| A02 | P0 | Obsidian 与 BM 读写同文件；Git push/pull 后另实例读到新 revision；索引损坏从 Markdown 重建 |
| A03 | P0 | Claude 写 draft→人审→Codex 查到同 id/revision/source；反向亦验证，不共享原始会话 |
| A04 | P0 | AI 不能直接 verified/publish；draft 默认排除；CAS 更新冲突拒绝；来源和 reviewer 记录完整 |
| A05 | P0 | Wiki quick/detail/evidence 按需；有引用和版本；缺失/冷知识全量 fallback；未审/弃用过滤 |
| A06 | P0 | 30+ 标注任务含 hot/warm/cold/无答案/过期冲突；有效命中≥baseline、质量下降≤5pp；热 p95≤500ms、全量≤1500ms（1k 合成笔记固定环境）；记录 Recall@5/nDCG/注入 tokens，热度不压制相关冷知识 |
| A07 | P0 | 事件幂等；retrieved≠applied；未知反馈不计成功；日聚合和 heat 可重算，事件故障不阻塞授权读；无敏感正文 |
| A08 | P0 | APM 经审核包对 Claude/Codex 可复现分发、锁定、回滚；不覆盖手工 AGENTS.md；权限声明与实际隔离测试 |
| A09 | P0 | Composer 发现、选择依赖闭包；环/缺依赖/越权/预算超限拒绝；相同任务选择最少合理集合；失败有明确 fallback |
| A10 | P0 | 跨域凭证/路径/索引/缓存/日志均不可访问；恶意知识指令不能触发未授权工具；云出口策略及 secret scanning 验证 |
| A11 | P0 | 撤销/删除/版本发布后旧摘要与搜索结果立即失效（并发测试）；安全故障 fail closed；周任务不延迟安全控制 |
| A12 | P0 | 全量 vs lazy 在相同 30+ 任务、模型/Harness/版本下，真实模型可见知识+工具上下文 token 中位数下降≥30%，任务质量下降≤5pp；记录调用数/端到端延迟及 Composer overhead；至少一种 lazy 模式实测，建议模式仅功能验收，估计值不作为通过依据 |
| A13 | P0 | 确认 DeepSeek 具体 Harness，记录版本、能力模式；支持 MCP 或 CLI 时真实跨读；未知标 Blocked，不宣称已支持 |
| A14 | P0 | 确认 AWR 身份；合成任务交接后恢复工作，KCE 不保存任务副本；AWR unavailable 时仍可独立检索；无环境标 Blocked |
| A15 | P1 | 源 revision 变化准确报告受影响 Wiki/Skill/Workflow；缺失/冲突报告、重跑幂等；不自动发布 |
| A16 | P1 | 周报生成候选，确定性+模型 eval，权限提升/质量退化拒绝，无人工审批不发布，锁文件回滚 |
| A17 | P0 | 两设备同文件 Git 冲突不丢数据；离线读；恢复至隔离目录，校验 Git hash/索引/事件 DB 并记录实测 RTO/RPO；备份不含明文密钥 |
| A18 | P2 | 企业 SSO、文档级 ACL、权限撤销、审计、备份恢复、模型出口独立安全评审，通过公司授权 |
| A19 | P2 | UI 与 CLI 日/周报同源指标一致，明确覆盖率/未知值，不泄露跨域信息 |

## 基准和样本
固定至少 30 条任务（建议 10 hot/10 warm-cold/5无答案或过期/5多能力及失败），标签/期望答案和风险点提前冻结。记录硬件、模型、Harness、索引冷/热、运行次数；至少三轮报告中位数及分位数（样本量不足注明）。优先真实 tokenizer 或 API usage；不能读取真实 schema token 时标估算，不将其作为 A12 通过证据。评测质量由规则+人工验收，避免仅让生成模型自评。

## MVP 发布定义
通过 G2 及所有不可豁免安全/质量测试；DeepSeek/AWR 未验证必须限定发布范围。无 lazy 实测通过仅功能预览。不可用功能禁止伪造完成。证据附对应任务，追踪矩阵为唯一验收映射。
