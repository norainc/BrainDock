# G0 后续可执行任务与首个 P0 计划

更新日期：2026-11-30。依据 [G0 正式放行矩阵](G0-GATE-20261130.md)、docs/16–18。本文定义交付与验收，不维护第二份任务运行状态；实际状态由本项目 AWR ledger 管理。**已限定放行 KCE-004 本地离线合成域基础开发，未认证真实资料接入或完整产品。**

用户最新调整（ADR-019）：Claude Code 模型交互、其参与的跨 Harness/Token/AWR 验证，留到系统开发完成后，在另一台电脑完善测试。本机不安装 Claude Code；不因其凭证缺失单独卡住开发。以下涉及 Claude 的模型实验均后置，当前先完成 Obsidian/BM/Git、现有 Codex/DSH 及其他安全 G0。最终 Claude 子项不得标 Pass 或据此宣称兼容。

已取得的 V02/V03 证据见 [真实 Vault 闭环](G0-VAULT-REPORT.md)：10/10 限定复测通过；不再重复安装或重做相同 UI 编辑。下一步补强 APM 指令/hooks 边界、G0 沙箱隔离和本机 Harness/工具暴露测量路径。完整产品验收仍保留。

最新已执行：[Harness 续验](G0-HARNESS-REPORT.md)。直接 BM 启动失败已定位并通过原生关闭横幅修正，真实 Codex 模型正确读回共享笔记；full/proxy 两条真实调用与 usage 可观测，单任务代理累计输入更高，不构成 A12 结论。DSH 安装版公开 probe 已发现 BM/full/proxy 工具并正确关闭连接；DSH 实际注册、模型读回和 native/PTC 仍未验证。此前 [沙箱/APM 续验](G0-UPDATE-20261129.md)的 68/10 项证据保留。

当前下一步：补 DSH 实际注册/读回与 native 模式的观测，整理 Private Git 远端策略的实测边界，并按 docs/16 复核 G0 放行矩阵。需区分 G0 可行性验证与 G1/G2 实现后的产品验收，不把未实现的全部功能误当 G0 前置，也不通过阶段划分豁免安全。完整 A12 需先固定显式模型 ID、输入/评分及缓存条件，不能拿本轮 smoke 的默认模型和不同轮次累计 usage 直接比较节省率。

## KCE-001：收敛已发现的接口与设计问题

依赖：无。验收：V01、V07/V08 身份确认、G0 正式报告。

- 本轮交付报告、固定版本/许可证/发行哈希、负向实验、ADR-013–018、追踪映射；原始失败与复测均保留。
- 后续实现只能使用本次验证的接口，版本升级重新执行相关实验。BM 的软件版本与其 MCP serverInfo 框架版本分开记录。
- 完成判据：报告内容、证据文件、链接及哈希一致；AWR 绑定可验证证据后才允许完成任务，不能以生成报告直接宣布整个 G0 通过。

## KCE-002：补齐基础组合真实闭环

依赖：KCE-001。验收：V02–V04；提供 A02/A08/A17 前置证据。

1. Obsidian 1.15.1 隔离安装与真实 UI 编辑、独立 BM/Git 重放已执行，见真实 Vault 报告；不重复安装。Claude 按 ADR-019 后置，不因本机无账号单独卡住 P0，不修改全局配置。
2. 新建合成 Vault；Obsidian 实际编辑 note 的正文、Quick/Evidence、自定义 YAML 和关系；BM CLI/MCP 读回相同 KCE id/revision/source。记录前后文件 hash、编辑结果、索引观测时间，不用脚本写文件冒充 Obsidian。
3. 将同一合成 Vault 接到两个本地 clone 的 BM 独立 config/DB；push/pull 后第二实例重索引、读回新版本；冲突暂停发布，保留双方。先用 local bare，真实 private remote 的凭证/访问策略另测，不创建未知用户账户/仓库。
4. 索引损坏试验仅在可重建副本中进行，使用官方命令恢复；记录 SHA、id/revision/source、恢复耗时与缺失数据。SQLite 使用 backup API，禁止复制活动 WAL 冒充完整备份。
5. 扩展 APM fixture：含 instruction primitive、预存 AGENTS/CLAUDE、重复命名、被篡改包及不可信 lifecycle；dry-run 比较全写入集；--frozen 校验；远程 commit 固定和旧 lock/源恢复；全程使用 scratch root/APM_HOME。

完成判据：V02/V03 完整闭环通过、V04 的新增安全/指令覆盖风险有结果和安全策略。任何失败保留，不能通过 --force 掩盖。

## KCE-003：多 Harness、Composer 与安全门禁

依赖：KCE-001；跨读依赖 KCE-002 的共享 Vault。验收：V05–V09；A03/A09/A10/A12/A13/A14 的前置证据。

1. 固定 Claude Code、Codex CLI/桌面、DSH 0.2.2-rc.3 的实际版本和模型/profile。DSH 已有安装，不升级真实用户实例；需要试验配置时使用独立 DSH_HOME/合成工作区。候选 0.2.3-alpha.3 只能在另外环境测试。
2. Claude 仅写 draft→独立 reviewer 审核→Codex 读取，再反向；DSH 做相同读取。保存 id/revision/source/摘要，禁止复制真实原始会话作为知识。
3. 用至少 12 个合成工具测 full、native_lazy、proxy_lazy、recommendation_only。记录真实每轮模型输入工具定义、knowledge/skill 内容及 usage，确认全量工具没有从别处重复注入。无法观测时记 Blocked，不用 JSON bytes/字符数换算 Token 过门禁。
4. 在运行前冻结 ≥30 条分层任务、期望行为和评分；三轮、同模型/版本/预算；记录 token 中位数、质量、调用数、p50/p95、额外工具轮次及 Composer 开销。A12 ≥30% Token 降幅、质量下降≤5pp 不变。G0 要确认测量路径可行，G2 才做完整产品效率验收。
5. 若测 proxy，独立覆盖 plan 短 TTL、身份/版本绑定、白名单、typed_args、输出上限、取消/超时、幂等、预算、撤权、独立高风险批准。不得把 g0_dummy_mcp.py 直接变成产品通用执行器。
6. AWR 合成工作在 Claude 中 claim/checkpoint 后结束；Codex 用明确项目/会话 resume，核验来源新鲜度、claim 冲突及证据引用。再验证 AWR 停止/不可达不阻断 KCE 独立检索；若 KCE 尚无运行实现，该部分保持未测，G0 先验证外部边界与可实现方案，A14 在 KCE-012 完整验收。
7. 两个真实不同 OS 身份或可证明的沙箱：独立根/凭证/索引/日志/模型出口，agent 仅 inbox 写入，正式区只读；跨域路径、symlink、凭证、缓存、恶意 note、并发撤权、出口禁止、事件写失败与损坏恢复负向测试。

完成判据：除 ADR-019 明确后置的 Claude 模型子项外，基础组合和本机可用客户端满足 G0；DSH 支持范围明确；真实工具暴露和 Token 测量路径可复验；安全未通过不能以“仅功能预览”绕过。AWR 深度 Adapter 仍是 P1，KCE 不建立任务状态副本。最终 Claude 兼容验收在另一设备单独补齐。

## G0 复核与放行

由当前证据更新 G0-REPORT、docs/21 和必要 ADR；逐项核对 docs/16 G0 门禁。真实未测项继续用 Blocked/Not tested。需要限定范围时写明功能及验收影响，禁止修改阈值去覆盖失败。放行记录应绑定固定源码/输入版本和证据 hash，不能只有主观“可行”。

## 门禁后首个 P0：KCE-004

依赖：**G0 放行记录及 AWR 前置任务核验**。验收：A01、A10 的基础子项；按 ADR-026 仅在本地离线合成域实现。

交付顺序：

1. 单 Python 包最小骨架、固定经验证 Python/依赖与本地 CI 入口；不建 Web UI、服务集群或新任务平台。
2. 冻结 KCE canonical 元数据与 BM 白名单映射；分类 domain 与 deployment domain_id 分离；稳定 ID 和发布 reviewer/provenance 存储格式明确。
3. 先写失败夹具：重复 ID、未知字段、路径/symlink 越界、无来源发布、缺 reviewer、非法状态提升、跨域配置及不允许模型出口。
4. 最小 validator/受信配置加载使这些用例拒绝；两合成域各自通过合法初始化。安全凭证/沙箱的真实执行测试与 Schema 检查分开报告。
5. 确定性离线检查、文档/接口同步、回滚说明和 AWR 证据绑定。通过后再接 KCE-005/006，事件采集和权限约束不延后。

验收证据：每个拒绝场景的退出码/错误码和未写入证明；合法样例通过；目标目录/凭证/日志互不访问；依赖锁、源码版本及检查命令可复现。没有安全回归证据不将 A01/A10 标 Pass。
