# KCE-014 既有验收证据与缺口矩阵

用途：在开始 KCE-014 重测前，盘点 A01–A14、A17 已有原始证据。此矩阵是范围盘点，不是新增实测或验收结论；组件任务完成、AWR 来源完成都不自动令相应验收 Pass。门槛沿用 [docs/17](../17-ACCEPTANCE-CRITERIA.md)，G2/MVP 仍须逐项实证。

状态列是本次盘点建议：`Fail` 表示已有实测违反固定门槛；`Not tested` 表示仅有部分/相邻子项证据或缺完整场景；`Blocked` 表示明确依赖当前不可用的外部环境/授权。未把 Deferred、组件 Pass 或估算值写成整项 Pass。

| 验收 | 已有原始证据与实测子范围 | 未验内容 / 缺口 | 建议整项状态 |
|---|---|---|---|
| A01 双合成域与配置安全 | [KCE-004](KCE-004.md)、[KCE-006](KCE-006.md)、[KCE-007](KCE-007.md)：配置/schema、路径边界、两个独立合成域事件库、受信审核和 UID 隔离夹具；KCE-013 实际单域恢复隔离收据。 | 未有一份当前冻结的端到端 A01 结果证明相同 schema 的两个部署同时具备独立凭据、进程、索引和完整隔离；容器/目录夹具不等于双域生产认证。 | Not tested |
| A02 Obsidian/BM/Git 闭环 | [G0-OBSIDIAN](G0-OBSIDIAN.md)、[canonical replay](G0-obsidian-canonical-replay.json)、[KCE-005](KCE-005.md)、[KCE-007](KCE-007.md)：Obsidian 编辑、另一实例读取、BM 公开接口、Git 同步/重建子项；KCE-013 有本地 bare/双 clone 冲突与恢复。 | 需把既有同文件编辑、独立实例新 revision、索引重建的原始 hash/版本证据与当前实现核对。合成本地 bare push/pull 是有效协议实测；docs/17 不额外要求公网供应商认证。首次字节不一致失败仍保留。 | Not tested |
| A03 Claude↔Codex 知识闭环 | [G0-GATE](G0-GATE-20261130.md)、[G0-HARNESS](G0-HARNESS-REPORT.md)、[KCE-012](KCE-012.md)：Codex 真实模型读写合成稿、Codex 间跨读及 DSH bridge 受信合成审批后的跨读。 | Claude 模型双向“写 draft—真人审核—另一 Harness 查同 ID/revision/source”未执行；DSH 模型也未执行。ADR-019 指定 Claude 在另一设备最后补验。 | Blocked（Claude 设备/模型验收待后置；其余子项仍需） |
| A04 人审、CAS、来源记录 | [KCE-007](KCE-007.md)、[KCE-012](KCE-012.md)：合成受信 OS reviewer、CAS/冲突拒绝、来源失效、撤销/删除及 MCP 未审拒绝。 | 真人审核流程与部署身份认证、完整真实出口、并发/故障全链路未形成 A04 端到端验收；合成审批不代表真人审核或企业身份。 | Not tested |
| A05 Wiki 渐进读取与 fallback | [KCE-008](KCE-008.md)：合成批准正文 quick/detail/evidence/full、来源版本、缺章节回退及撤权拒绝；[KCE-009](KCE-009.md)：Router 检索/过期过滤子项。 | 冷知识/缺失检索 fallback、未审弃用过滤在当前完整产品路径需统一验收。模型回答质量归 A06，不另外作为 A05 条件。 | Not tested |
| A06 检索质量/时延基准 | [KCE-009-eval](KCE-009-eval.json)、[冻结任务](KCE-009-tasks.json)、[硬件](KCE-009-hardware.json)、[KCE-009](KCE-009.md)：1,000 合成笔记、固定 33 任务、三轮，排名指标及延迟实际测量。 | **已知 Fail：全 33 任务 full p95 为 2962.11/2963.70/3029.87 ms，高于 1500 ms。** 无答案路径主要超时；根因未证。无模型任务质量/人工评分及真实注入 token。热组 p95 405.83/400.33/442.51 ms 不能代替全量门槛。 | Fail |
| A07 事件、幂等、聚合与热度 | [KCE-006](KCE-006.md)、[KCE-009](KCE-009.md)：事件格式/幂等/冲突、retrieved 与 applied 区分、反馈和热度子项；事件故障只读降级。 | 日聚合/heat 完整覆盖率、事件故障部署边界和无敏感正文的全面 secret scan 未验；KCE-006 明确未实现日聚合/heat，不能仅凭后续 heat 组件认整项通过。 | Not tested |
| A08 APM 多 Harness 分发 | [KCE-010](KCE-010.md)、[KCE-010-apm](KCE-010-apm.json)、[KCE-010-os-final-2](KCE-010-os-final-2.json)：APM 原生锁/冻结/回滚/冲突保留/未信任 lifecycle 跳过及合成 Windows/Linux 隔离子项。 | Claude 模型发现/实际加载、真实 Capability Git clean clone 分发、全部 Skill 行为及部署权限认证未验；本地文件复制和容器边界不构成完整 A08。 | Blocked（Claude 模型按 ADR-019 后置；其余子项仍需） |
| A09 Composer 选择与降级 | [KCE-011](KCE-011.md)、[KCE-011-tests-final](KCE-011-tests-final.json)：依赖闭包、环/缺依赖、权限/许可、预算、失效与 fallback 的确定性组件测试；[KCE-012](KCE-012.md) 有六工具实际接入子项。 | 缺少生产受信目录/实际部署策略下完整任务集合的最少合理能力质量评估；组件启发式不证明任务选择质量或全链路授权。 | Not tested |
| A10 跨域、恶意内容、出口与秘密扫描 | [G0-GATE](G0-GATE-20261130.md)、[KCE-007](KCE-007.md)、[KCE-010](KCE-010.md)、[KCE-012](KCE-012.md)、[KCE-013](KCE-013-recovery-final.md)：有限跨域/UID/只读/无网络和恶意工具边界负测；MCP 标记不可信数据。 | 全部出口（含宿主工具、云模型路由）认证、真实双 OS 账号/凭据隔离、全库/日志/备份 secret scanning 未完成。局部拒绝测试不是全出口认证。 | Not tested |
| A11 撤销/删除即时失效 | [KCE-007](KCE-007.md)、[KCE-008](KCE-008.md)、[KCE-009](KCE-009.md)、[KCE-012](KCE-012.md)：批准/来源/并发撤销和读取前后复核、搜索拒绝子项。 | 当前 Harness 所有输出缓存/摘要/检索出口并发竞态需统一复验；组件的即时失效结果不能覆盖全部出口。远程/断电边界另记，不扩大 docs/17 A11 条件。 | Not tested |
| A12 全量 vs lazy 实际效率 | [G0-HARNESS](G0-HARNESS-REPORT.md)、[KCE-011](KCE-011.md)、[KCE-011-cost-observations](KCE-011-cost-observations.json)、[KCE-012](KCE-012.md)：单任务 full/proxy、MCP schema 12→3、usage 和延迟路径已观察；Composer 明确 `recommendation_only`。 | 缺相同模型/Harness/版本的 30+ 任务、三轮真实模型可见知识+工具 Token、质量差≤5pp、调用数/延迟/Composer overhead 全量对照。单任务 usage、schema 缩小、内容字节不是 A12 通过证据；native lazy 未实测。 | Not tested |
| A13 DeepSeek Harness 兼容 | [G0-dsh-probe](G0-dsh-probe.json)、[KCE-012-dsh-final](KCE-012-dsh-final.json)、[KCE-012](KCE-012.md)：确认 DeepSeek Harness 版本并实测公开 bridge probe、连接关闭及 SDK 工具读写；Codex/DSH 合成稿跨读。 | DeepSeek 具体模型 profile 的真实跨读、native/PTC 和受支持集成模式未测；报告明确没有独立获准模型路由。 | Blocked（真实模型/许可路由缺失；不得宣称兼容） |
| A14 AWR 身份、恢复与降级 | [KCE-012-awr-final](KCE-012-awr-final.json)、[KCE-012](KCE-012.md)：真实本地 AWR 身份、claim/checkpoint/resume 与 KCE 不存工作副本；AWR 不可用时独立检索子项。 | Claude 参与的 Harness 间交接仍依 ADR-019 后置；没有覆盖所有 Harness 的真实工作恢复认证。 | Not tested |
| A17 冲突、离线与灾备恢复 | [KCE-013-recovery-final](KCE-013-recovery-final.md)、[KCE-013-disaster-second](KCE-013-disaster-second.json)、[KCE-013-os-second](KCE-013-os-second.json)、[KCE-013-seal-final](KCE-013-seal-final.json)：本地双 clone 同文件冲突保留、bundle/损坏拒绝、隔离目录恢复、事件/索引核对、AES-GCM 密封、Linux UID 实际拒绝及一次 RTO/RPO 测量。 | 两物理设备、Windows 多用户 ACL、真实远端/供应商、断电恢复、长期定时备份/RPO、密钥托管和安全擦除未验。单机 Linux UID 与合成 Git 不等于两设备/企业灾备认证。 | Not tested |

## 基线盘点结论

- A06 已有直接违反固定时延门槛的实测，必须保留 Fail，先诊断/修复，再用原 33 任务、1,000 笔记和不变门槛复验。
- A12 没有符合条件的真实 Token/质量对照。不得用组件测试、字节数、schema 数量或模型 usage 单任务估算通过。
- Claude、DeepSeek 模型、真实双域/出口、第二物理设备和 Windows 多账号等子项按上表保留 Blocked/Not tested；门禁不豁免。
- KCE-013 的本地合成 Git、AEAD、UID 与恢复证据是有效子项，但不证明 A17 全项或 G1/G2。KCE-001–013 的 AWR 完成状态也不是 A01–A14/A17 的完成凭证。

## 盘点方法与限制

只读核对 `docs/17-ACCEPTANCE-CRITERIA.md`、`docs/16-DEVELOPMENT-ROADMAP.md`、`docs/19-ADR.md`、`docs/21-TRACEABILITY.md`、README、连续开发计划及上述 KCE/G0 报告和原始 JSON。所列文件在本次盘点时均已用文件存在性检查确认。未运行脚本、测试、模型调用或外部连接；未读取凭据；未修改原始证据。本文件不记录 AWR 当前 session/claim 状态，需由主 agent 另行按实时来源核验。

实际执行署名：Codex 执行环境；指定模型 `gpt-6-luna`。底层会话/模型身份无法由本次只读盘点独立验证。
