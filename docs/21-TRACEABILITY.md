# 21 · 需求、任务、验收追踪

## KCE-014 正在真实验收

2026-12-03 的某一源码快照曾通过实际 stdio [失效19项](evidence/KCE-014-invalidation-current-20261203.json)、[事件8项](evidence/KCE-014-observatory-live-current-20261203.json)及[外改/能力漂移10项](evidence/KCE-014-drift-live-current-20261203.json)。之后核心路径/缓存代码又有变更；这些旧回执只证明其记录的版本，不能再说 SHA 匹配当前源码，须在最终代码冻结后复验。它们不等于并发发布全覆盖、模型全出口或完整 A10/A11。

F05/F06/F08及A01–A14/A17的[进展、失败与缺口](evidence/KCE-014-progress-20261203.md)记录当前证据边界。1,000篇均经官方prepare/approve，原33任务只映射ID。旧三轮full2542/2493/2672ms、hot2554/2532/2918ms失败保留；路径优化后full720–749ms达标但hot720–744ms仍失败。ADR-046–048进一步优化纯解析与精确路径，显式采用仅owned请求内的递归不可变控制输入快照；lookup每次新读控制摘要及Schema、词法祖先元数据，正文/来源/有效性不缓存，终检仍fresh parse及全路径。

2026-12-05新夹具冻结同一1000批准与100事件种子，原33任务三轮hot p95为429.2006/431.3566/433.0995ms、full为704.8152/697.6295/709.5787ms；性能及排序子项通过，[主agent对99行及p95独立重算](evidence/KCE-014-performance-verified-20261205.json)。当前源码ZIP SHA为18365dd34047807e99c3b88b3d8560d674ef16b75049e28f7123d302a2350996；[CI282](evidence/KCE-014-tests-snapshot-20261205.json)exit0、281通过1项真实leaf8.3缺失跳过。当前真实stdio基础19及[失效19](evidence/KCE-014-invalidation-snapshot-20261205.json)已过，同源事件8、漂移10、Linux双域56+8已结束且源码SHA核验通过，见[安全核验汇总](evidence/KCE-014-safety-verified-20261205.json)。旧模型注入7项只覆盖CLI0.173；当前[0.174单场景12项](evidence/KCE-014-native-0174-20261207.md)及独立复核已过。新profile曾触发原生插件GitHub fetch，旧回环限定被推翻并保留失败；配置缓解不等于OS全出口认证。旧CI与旧回执仅覆盖其记录版本。固定CLI0.174的[198单题质量](evidence/KCE-014-quality-0174-20261206.md)已完成，双方三轮均33/33、规则差0pp；保留1次quota及显式补测。仅合成引用/弃答/冲突规则通过，人工质量、真实知识+工具Token/lazy及完整A06/A12仍Not tested；这不是完整安全或G1/G2放行，不进入KCE-015，任务状态只查AWR。

2026-12-07[当前全量合成恢复](evidence/KCE-014-full-recovery-20261207.md)：1,000实时grant及正式正文、1,000草稿、100能力，2,203文件snapshot/2,206文件密封；21项和主agent独立6项通过，独立AI复核无Must。新本地合成Git/bare恢复全部blob、官方BM逐1,000篇读回，旧控制仅audit。RTO235.2236056s/RPO144.155242s、事件102→101丢后1行；仅本次新事件窗口，不是第二硬件/长期SLA或完整A17。原库完整树未改。

## KCE-013 本地合成Git冲突与加密恢复

F13/A17本地合成实施见[续验](evidence/KCE-013-recovery-final.md)：真实本地bare/双clone冲突及双方引用保留，单域显式文件/一致SQLite backup，固定版本AES-GCM、独立密钥、隔离Git/收据恢复、1k新索引及100个有效draft能力目录同快照恢复。CI214、独立53定向、原生16/最终封存5/能力6/实际Linux身份21和此前离线BM12分别记录，不合并为完整A17覆盖率。旧批准不自动恢复，实际跨UID读钥EACCES，密钥/源/模型挂载分离。

初轮将“暂不提交”扩大为禁止合成Git属解释过宽，已按continuation澄清并原生解除误阻塞；[历史部分记录](evidence/KCE-013.md)和失败不覆盖。AWR三条本地合成任务契约已有实际依据，任务状态仍只查AWR。真实第二硬件、Windows多账号、远端服务、断电、长期RPO/密钥托管、现行撤权跨离线设备同步与全面秘密扫描未认证；不能把同机双clone/Linux UID当相应认证。原生RTO142.93秒/RPO70.61秒（实际丢后续1事件），沙箱RTO428.85秒均为明确样本，不保证生产灾备。KCE-014继续核完整A17及A01–A14，G1/G2不自动放行。

## KCE-012 受控接入子项

F09/F10、A03/A13/A14子项见[KCE-012](evidence/KCE-012.md)：受信固定域/客户端sidecar、六工具白名单、原始资料只写同归属draft、整份策略/知识批准/能力快照末尾复核；真实Codex读/写/能力建议和失败路径，DeepSeek安装版公开桥接实际跨读已审Codex合成稿、写draft及拒绝路径。独立合成AWR原生checkpoint/interrupted/resume及命令不可用时KCE独立检索已验，不存任务副本。

完整A03的Claude双向模型闭环按ADR-019 Not tested；DeepSeek live profile/native/PTC/模型仍Not tested，A13不整项Pass；A14的Claude模型交接仍未验。合成受信审批不冒充真实人审或Windows多身份认证。A10全出口/云路由/secret scanning、A12真实Token、G1/G2及KCE-009全量A06性能失败保持原门禁。任务状态只查AWR，不以本段替代来源状态。

本表为范围映射，真实任务执行状态由 AWR 维护。当前 A01–A19 均未完整验收；KCE-004 已有离线基础子项证据，不代表部署或完整产品通过。

| 需求 | 设计文档 | 实施任务 | 验收 |
|---|---|---|---|
| F01 | 02,03,04,13 | 004 | A01,A10 |
| F02 | 02,11,20 | 005,012 | A02,A03 |
| F03 | 03,13,15 | 007 | A04,A11 |
| F04 | 05,06 | 008,009 | A05 |
| F05 | 06,07 | 009,014 | A05,A06 |
| F06 | 07,14 | 006,009 | A07 |
| F07 | 04,11 | 010 | A08 |
| F08 | 08,11,15 | 011,014 | A09,A12 |
| F09 | 11,18 | 012 | A03,A13 |
| F10 | 12 | 012 | A14 |
| F11 | 03,09 | 007,015 | A04,A15 |
| F12 | 10 | 016,017 | A16 |
| F13 | 20 | 013 | A17 |
| F14 | 13 | 018 | A18 |
| F15 | 07 | 019 | A19 |

## 一致性检查
- P0 包含来源记录、草稿审核、即时撤销、事件采集、基础 Eval、恢复演练；不将 P0 验收依赖推迟至 P1。
- P1 只增加每周血缘/能力分析及维护；无需另一个任务平台或 UI。P2 企业认证和 UI 不属于个人 MVP 门禁。
- AWR 边界测试在 P0；深度集成 P1；不新建 Context Package。
- DeepSeek 未确认允许受限范围发布，但明确 Blocked；Composer 无真实 lazy 节省则功能预览，不宣称完整 MVP；安全/质量不豁免。
- 所有接口均为提案，G0 依赖验证后修订；未测结果不可标 Pass。

## 2026-11-29 G0 证据映射

当前门禁以 [2026-11-30 G0 放行矩阵](evidence/G0-GATE-20261130.md)为准：限定允许 KCE-004 本地离线合成域开发。admission 16 项、真实模型 draft 7 项和 APM Skill 实际发现补齐前置；13 项复核同时检查原生 BM 失败留存和实际事件序列。ADR-025/026 明确原生 BM 方案不可直接上线及后续安全门禁；历史 Blocked 段落保留时间语境，未将 A01–A19 标记完成。

2026-11-30 边界调查：[BM 实际受限边界验证](evidence/G0-BM-BOUNDARY-20261130.md)发现原生 BM accepted/异步物化会产生“磁盘只读但 DB 正式读视图已变”；ADR-025 将其列为接入硬约束。调查当时 G0 未放行，后续 admission、污染拒绝及真实 draft 写入复测形成上方限定放行矩阵。历史容器/协议 Pass 不替代全链路授权。

最新证据：[Harness 续验](evidence/G0-HARNESS-REPORT.md)。真实 Codex 模型调用 BM 正确读回 Obsidian/Git 合成笔记的 id/revision/sources/hash；原生关闭横幅修正启动失败（ADR-024）。full/proxy 实际成功序列为 1/3 次调用；已取得 usage，当前单任务代理累计输入更高，A12 仍未验收。DSH 安装版公开 probe 验证 BM/full/proxy 发现及连接清理；A13 实际模型读回仍未测。下表及后续段落保留前轮观测，完整产品验收状态未升级。

前轮补充见 [G0 续验报告](evidence/G0-UPDATE-20261129.md)：V04 新增 APM 指令/lifecycle/冲突 10 项通过，V09 新增容器双域 68 项通过；V06 实际 Codex 请求证实 12→3 schema。该轮 V05 直接启动失败和真实模型超时保留，后续已按上方续验修正。ADR-022/023 收敛沙箱执行链、版本固定和部署验收，仍不等于产品通过。

产品 A01–A19 尚无完整验收通过记录；下表仅为前置证据，实际任务状态在 AWR。

| G0 范围 | 需求/验收前置 | 证据 | 结论 |
|---|---|---|---|
| V01–V09 / KCE-001–003 | 全部 P0 前置 | [G0-GATE](evidence/G0-GATE-20261130.md)、[历史 G0-REPORT](evidence/G0-REPORT.md) | 限定放行 KCE-004 离线合成域；完整产品门禁保留 |
| V02/V05 BM 合成读写 | F02/F04；A02/A03/A05 | [BM 子实验](evidence/G0-local-bm.json)、[Obsidian 真实闭环](evidence/G0-VAULT-REPORT.md)、[真实 Codex](evidence/G0-HARNESS-REPORT.md) | Obsidian UI→BM/Git 及真实 Codex 只读 smoke Pass；Claude Deferred，DSH 模型未测 |
| V03 Git | F02/F13；A02/A17 | [合成 Git/Schema](evidence/G0-local-schema-git-bm.json) | Git 子实验 Pass；该报告首轮 BM 失败，复测另列 |
| V04 APM | F07；A08 | [分发](evidence/G0-apm.json)、[漂移/回滚](evidence/G0-apm-adversarial.json) | 合成 Skill Pass，未作完整 A08 验收 |
| V06 Composer | F08；A09/A12 | [协议 PoC](evidence/G0-mcp.json)、[真实调用/usage](evidence/G0-HARNESS-REPORT.md)、ADR-016/024 | 12→3 schema 及真实调用可观测；代理单任务累计输入更高；完整 A12 未验收 |
| V07/V08 | F09/F10；A13/A14 | [AWR 登记](evidence/AWR-registration.json)、[DSH probe](evidence/G0-dsh-probe.json)、报告版本表 | 身份及 DSH 安装版发现已测；跨 Harness 交接/DSH 模型仍未验收 |
| V09 | F01/F03/F13；A01/A10/A11/A17 | 报告负向实验、ADR-015 | 有限拒绝测试 Pass；安全域/并发故障 Blocked |

[后续任务及 KCE-004 放行条件](evidence/G0-NEXT-TASKS.md)；ADR-013–018 记录本次接口、权限、重复建设和工具暴露决策。不降低原有验收阈值。

用户随后明确后置 Claude Code 模型验证（ADR-019）：A03/A12/A14 中 Claude 模型参与部分保留 Deferred/Not tested，系统开发后在另一设备补验；不因其认证缺失单独阻塞 P0。G0 限定放行不豁免安全、质量及最终兼容性验收。

## KCE-004 基础子项证据
KCE-006 基础子项见 [事件基础验证](evidence/KCE-006.md)：event_log/WAL/初始迁移、严格采集、幂等、域和链接拒绝、显式保留/backup、JSON/Markdown 报告及观测故障不影响授权读，对应 A07/A10 子项。日聚合/heat、OS 隔离、secret scanning、加密恢复和全链路覆盖未通过，整项不标 Pass。


KCE-005 基础子项见 [受控 BM Adapter 验证](evidence/KCE-005.md)：固定 project 的公开接口、受信批准/实际内容一致性、inbox 新建和同步后索引协调对应 A02/A03 前置，拒绝测试同时为 A04/A10/A11 提供子项证据。未实现持久发布、完整身份或 OS 执行边界，不将这些验收整项标 Pass。

| 实施范围 | 验收映射 | 证据与界限 |
|---|---|---|
| canonical Schema、BM 白名单字段、draft/reviewer 本地校验 | A01/A10 基础子项 | [KCE-004](evidence/KCE-004.md)；不实施真实发布、身份认证或撤权 |
| 域配置、路径越界/链接/重叠拒绝、provider 默认拒绝 | A01/A10 基础子项 | 合成目录确定性测试；不是 OS/网络执行边界认证 |
| CLI、只读校验、离线 CI 检查入口 | KCE-004 工程基础 | `ci/check.py`；云端 CI、分发安装及 Git 提交尚未执行 |

V02/V03 续验：[canonical replay](evidence/G0-obsidian-canonical-replay.json) 10/10 Pass，实际 Obsidian UI 修改、另一 Git/BM 实例读取、关系与公开索引重建已测；[初轮字节不一致 Fail](evidence/G0-obsidian-loop.json)保留。ADR-020/021 约束索引写回与 LF/hash；不将该结果升级为完整 A02/A17 或 G0 通过。

## KCE-007 受控发布基础子项

F03/F11、A04/A11 子项见 [KCE-007](evidence/KCE-007.md)：实际 OS 审核指纹、独立候选/来源收据、CAS、pending/index 二次激活、原版本保留、撤回/删除、外部修改与依赖失效、最后输出复核、跨进程写锁和三身份合成 OS 夹具。81 项 CI、Windows BM 12 项和 OS 25 项分别记录，不能相加当作完整验收覆盖率。

当前开放的正式 read 内部 API 和 reviewer CLI 已有子项证据。Router/摘要/section/MCP 全出口、实际认证 Harness、Windows 多用户部署、发布事件全链路、远端 Git 及断电/完整恢复仍待后续任务。A04/A11/G1/G2 整项不标 Pass，真实资料接入继续禁用；不改变 G0 原生 BM 污染 Fail 或 A12 Token 门槛。后续 KCE-008 依赖本轮基础，按 Wiki section、capture/distill 草稿与证据链实施。

## KCE-008 Wiki 基础子项

F04、A05 子项见 [KCE-008](evidence/KCE-008.md)：quick/detail/evidence/full 的整文授权后切片、完整/片段 hash、来源版本、缺章节原文回退、保守预算拒绝，以及 capture/distill 仅写 inbox draft 的证据链。原文/依赖失效在章节出口仍拒绝，写后来源失效保留未审草稿但不返回成功。现为内部 API，未创建章节索引或调用模型。

完整 A05 的 Router 缺失/冷知识全量检索、模型任务回答及 A06 质量/性能仍留 KCE-009/014；Token 数仅保守单位，不能升级 A12。安全部署、发布事件全链路和真实资料门禁不变；真实任务状态只在 AWR。下一项 KCE-009 依赖 006/008，按确定性 Router、heat、fallback 与检索 Eval 开发。

## KCE-009 Router 与热度基础子项

F05/F06、A05/A06/A07 子项见 [KCE-009](evidence/KCE-009.md)：固定 BM 搜索契约、批准候选、最后整批复核、词项相关性门槛、纯相关性探索槽、未知热度与事件故障降级、过期 evidence_required、缺章节原文回退及预算拒绝。热度按版本和请求去重、14 天衰减，只有合格反馈/成功读取或应用计热；内部候选读取和 retrieved 不计有效使用。retrieved unknown 是准备返回尝试，不能推断客户端交付。

1,000 份合成笔记的固定 33 项任务、三轮 BM/KCE 实际检索用于诊断排名和请求延迟；测试批准夹具与真实 PublicationAuthority/BM CLI/MCP 小夹具分别报告。未执行模型回答、人工质量或真实 tokenizer/usage，完整 A06/A12 不标 Pass；原始性能及质量阈值不变，所有延迟结果必须按报告的设备、顺序和缓存边界解读。无新模型工具入口、无真实资料或认证部署，整项 A05/A07/G1/G2 仍未验。

本轮全 33 任务各轮 p95 为 2962.11/2963.70/3029.87ms，超过 A06 全量≤1500ms；无答案路径主要超限，BM baseline 同样较慢，具体根因未证实。此失败必须进入 KCE-014 的修复/复验，不能用 hot 正例 p95 或组件任务完成替代全量门禁。

## KCE-011 Composer 基础子项

后续F08/A09/A12组件见 [KCE-011](evidence/KCE-011.md)：内部确定性C0发现、依赖/optional/实时授权/许可/兼容性/出口过滤、预算内启发式覆盖、短时固定版本计划与正文出口复核，事件为unknown返回尝试。仅recommendation_only；完整A09/认证部署及A12真实30+同模型Token/质量均未放行，既有full/proxy单任务累计输入更高事实保留。无execute或新模型工具，用户样例仍draft；KCE-009全任务A06性能失败继续留KCE-014修复复验。

## KCE-010 能力目录/APM 基础子项

F07/A08 子项见 [KCE-010](evidence/KCE-010.md)：严格manifest、C0目录、固定源/正文/资源快照、精确依赖DAG、必需闭包权限、draft拒绝加载及漂移失败关闭；五个最小Skill保持draft，无自动执行/发布。APM0.39.1原生v4锁完成合成双target分发、重复frozen、源漂移拒绝、v2/旧源旧锁回滚、手工冲突保留、未信任lifecycle跳过；KCE只读审计三处原生集合与完整文件。

真实Codex仅两项无工具发现/静态拒绝smoke；Claude文件分发与模型发现严格分开，后者仍按ADR-019 Deferred。非root/只读/无网络合成容器不是实际Harness或Windows多身份认证；真实Capability Git发布、全部Skill行为、完整A08/G1/A10与企业接入未验。内容版本为SHA256快照而非Gitcommit，无提交/推送/部署/新依赖安装。下一项KCE-011接目录与Observatory，仅以真实特征确定推荐/加载模式，A12不因目录或文件字节缩小放行。KCE-009全任务A06性能失败继续保留至KCE-014修复复验。


## 2026-12-07 实际跨进程失效竞态

[并发验收记录](evidence/KCE-014-concurrent-20261207.md)补齐三种同用户跨进程竞态：官方BM实际读后暂停，管理员撤权/删除/正式发布新版后释放。撤权首次17项中的1个文案误判Fail原样保留，主另13项独立核验及AI评审确认实际CONFLICT且无泄漏；删除19项/主9项、新版20项/主10项全通过，独立实际评审无必须修。删除正文历史保留且SHA一致；新版四章节和搜索只返回revision2，旧revision1拒绝。当前源码没有产品改动，CI282全部77个输入文件再次逐SHA核对无差，无须重跑。周任务组合、A12真实Token/人工质量、完整出口/秘密扫描与外部兼容仍未验，完整A11/G2不放行。


## KCE-014 A01限定验收关联

[A01主核回执](evidence/KCE-014-a01-bound-20261207.json)20项通过，并经独立只读评审重核：既有双合成Linux沙箱同五schema实际只读挂载，八独立volumes及索引/private凭证0600/真实EACCES，CI列举非法metadata、重复ID和越界/链接拒绝。77个CI与39个双域输入SHA仍当前。A01按原句此限定合成环境Pass，无需重复已过场景；不是Windows多用户、实际模型、全A10或G1/G2通过。


## 2026-12-08 规范条件关联及实际补验

[evidence/A05补验](evidence/KCE-014-wiki-gaps-20261208.md)实际13/主10项及独立评审通过，补无Quick未使用笔记全文回退和外部deprecated失效；不夸为全部cold行为。[evidence/有限秘密形状扫描](evidence/KCE-014-secret-shapes-20261208.md)2200合成文件/1378286字节/0规则匹配，7项及主独立8项通过，路径/异常输出Must均修复；不是全面scan或A10通过。

[A07/A09审计](evidence/KCE-014-a07-a09-audit-20261208.md)逐原句核当前CI/live来源，不添加全局最优/真实模型执行硬条件。A07新增显式unknown feedback实际14项/主6项，未知留存但不计known/成功/heat，useful正对照贡献3，独评无Must；A07及A09按各自限定合成功能Pass，非真人反馈、实际Skill执行、A12效率或G1/G2整体通过。既有198题模型质量/性能/恢复不重跑，产品源码未改变。


## KCE-014 当前A04/A05闭环

[主agent21项当前关联](evidence/KCE-014-functional-bound-second-20261208.json)核CI77、原72源ZIP、真实角色负测与四章节引用版本，再联A05补验/版本竞态/事件与漂移，独立评审未发现A04/A05限定环境的字面缺项。A04/A05据此限定Pass，旧coverage里的未列detail/来源例等不再作为永久缺项；该变化没有调整docs17条件或阈值。汇总器首次缺元数据键、后未处理异步WARNING将ok拆行的两失败及原sourceZIP均保留；修后正负解析断言和21项关联通过，没有重跑产品测试。G1/G2/实际生产身份/人审/效率仍未通过。


## 2026-12-08 A08具体none声明关联

[新增实测](evidence/KCE-014-permission-binding-20261208.md)第二次父13/子19/主独立12项及实际AI复核通过：具体原生APM文件SHA→none策略→有效Docker配置与内核拒绝；旧现场不挂入，所有写探针只对新副本，draft仍不可加载，未执行Skill/模型。首次平铺目录夹具导致Registry契约冲突，原通用错误未记phase，失败/sourceZIP/退出容器保留，不推断其部分检查或唯一根因；新具名第二容器已实查停止exit0。来源绑定Must修为固定final ZIP+固定回执成员SHA+当前逐字一致，不依赖外部可变files字段。

APM16项旧分发/锁/回滚与手工文件因哈希未变不重跑。该probe非获准stable执行或真实Harness发现/消费，不单凭此判完整A08。固定镜像无pull/安装，Engine29.6.2及kernel6.18.58.1另存实际版本；CLI/pipe有界不等于失败容器自动退出。G1/G2保持未通过。

## 2026-12-12 A08 与 A11 既有证据复核

- **A08 合成分发与权限关联。** 重核 [APM 原生回执](evidence/KCE-010-apm.json)的 16 项结果及其在 KCE-010 冻结归档中的原始字节。对照[权限关联回执](evidence/KCE-014-permission-binding-second-20261208.json)及[独立核验](evidence/KCE-014-permission-verified-20261208.json)，43 个输入均与归档逐字节一致，当前工作区同内容（含一处 CRLF 差异）。父 13 项、容器内 19 项、原独核 12 项均为通过。上述证据支持合成双目标分发、锁定、回滚、保留手工说明及具体 `none` 声明的实测隔离；真实客户端消费、模型执行和其他权限组合按其各自验收项保留。
- **A11 周报并发子项。** [周报并发原回执](evidence/KCE-014-weekly-safety-second-20261208.json)23 项和[原独立核验](evidence/KCE-014-weekly-verified-20261208.json)13 项均通过。回执 SHA 在复原 CRLF 后吻合，源码 ZIP 与回执 SHA 一致；51 个输入在 ZIP 中逐字节吻合。工作区的 49 个共有输入内容吻合（含三处 CRLF 差异），另外 2 个运行时配置保存在归档内。历史现场覆盖实际周报运行期间撤权、四个章节拒绝、搜索返回空，且五个响应均发生在释放周报进程之前。此项补齐上文“周任务组合未验”中对现有 P0 周报的空缺；P1 周治理实现的联动仍由后续任务验收。

本次是对已提交回执的核证。A06/A12、A02/A10 和涉及其他设备的验收缺口仍约束 G1/G2。

## 2026-12-13 本机 A06 全量复验

在当前 Windows Python 3.12.10 环境导入 1,000 篇实际批准的合成笔记，使用原 33 道任务跑完三轮。热检索 p95 为 2742.58、2136.91、1941.25 ms，全量 p95 为 5691.11、4403.47、3928.04 ms。排序维持不低于对照，A06 本机性能子项失败。12 月 5 日的通过记录继续对应当时冻结的软硬件环境。当前回执、输入 SHA、剖析与同机 Linux 诊断见[验收进度](evidence/KCE-014-progress-20261203.md#windows-312-全量检索复验)。人工质量、真实 lazy Token、剩余安全与跨设备证据仍待完成，G2 保持未放行。

用户确认当前 Windows 3.12 主机就是 ADR-019 指定的另一台设备。A03/A14 的 Claude/Codex 验收可在该机准备；当前 Windows PATH 与常见安装路径未发现 Claude Code 可执行文件，获准的 Claude 模型入口也尚未核验。A17 的双设备 Git 冲突仍需原设备或一台可用的独立物理主机共同参与，并按验收要求保留双方现场证据。

## 2026-12-13 A06 独立模型盲评

用户决定跳过真人评审，改由 GPT-6-astra 独立盲评。评审模型仅收到匿名题面与证据，审读 33 种不同题面并将判断应用于完整内容一致的三轮记录。主 Agent 在读取分组映射前锁定 99 对的 198 项逐题评分，重核证据包散列、题号、评分完整性及每轮 33 对的组别归属。Basic Memory 全量组与 KCE Quick 组均为 99/99 通过，通过率差 0 个百分点。99 对的结构化回答逐对相同，结论适用于本批合成任务。验收机原始回执为 `runtime/kce014/independent-model-blind-review-20261213/review-summary.json`，SHA-256 `07471cc32c6ecd0dcbd4913e8262b3c30de4ea931d9ce1ee264a1f0954261326`。真人评审记为跳过，A06 性能失败与 A12 未完成的状态保持原记录，G2 未放行。

## 2026-12-13 A06 同机复测与分段定位

在同一 Windows 3.12.10 主机上复用 1,000 篇正式批准笔记及原 33 道题，使用同一 BM/KCE stdio 测试器跑三轮。热 p95 为 2361.80、1835.82、1440.94 ms，全量 p95 为 3320.87、2957.87、2976.41 ms。主 Agent 从独立保存的 99 行原始数据复算，排序维持不低于对照，冻结输入、代码、控制与能力文件前后一致。该轮复用的观测事件库除 100 条种子外已有 204 条事件。两项性能门槛均未达到。报告为 `runtime/kce014/authority-full-eval-20261212T192634/benchmark-windows312-volume-retry-20261213.json`，SHA-256 `054c10cb815873addffb0beb67f023c96957ebd467e86045dd6b18cfb2f38855`。

正式复测结束后，另在同一真实 Gateway 与 BM MCP 会话给两个固定任务各热身一次、计时三次。`hot-01` 的批准作用域进入、返回前路径校验及退出合计 718–818 ms，BM 搜索约 53 ms。`no-answer-01` 的 BM 搜索耗时 1989–5477 ms。两类输入均返回预期结果，笔记、批准文件和产品源码字节不变。原始诊断为 `runtime/kce014/windows-search-timing-20261213.json`，范围限两个样本。方向是将全量路径和发布一致性证明移到受保护的发布或同步边界，检索围绕授权版本及候选证据校验，同时为 BM 无命中保留可靠的索引就绪判断。该方向仍需安全设计及撤权、路径异常、损坏索引等负例验证，本轮未改产品代码。

## 2026-12-13 ADR-051 合成原型

Basic Memory 1.0.0 已安装版本的公开接口只读核查发现，项目状态接口要遍历项目文件，搜索接口没有 KCE 发布版本证明。默认开启文件监听时，首次全新合成 profile 已能命中样本，因此这次启动无法作为未索引负例。用另一全新 profile 关闭该次测试的实时索引，再通过官方入口分阶段验证：从未索引时返回 `UNAVAILABLE`，显式建立索引后同时得到预期命中与正常空列表，停止进程并保留原数据库文件后，模拟派生索引缺失再次得到 `UNAVAILABLE`。原 Markdown 字节保持。三项断言通过，回执为 `runtime/kce014/adr051-bm-readiness-8e3370e576c4/report.json`。产品 BM 适配器继续使用现有空结果就绪检查。

[LLM Wiki 设计](05-LLM-WIKI-DESIGN.md)与 [ADR-051](19-ADR.md)已明确拟实施的版本化 Quick、全文排序词项、按需证据读取及统一读取服务。A05/A11 覆盖章节回退、证据缺口、撤权和跨入口安全一致性，A06 仍使用原 1,000 篇、33 道任务和三轮门槛，A12 单独实测 Token。此条登记设计变更，未执行新产品路径或更新 G2 结论。

### ADR-051 首批读取优化

KnowledgeAdapter 复用首次批准校验时已经解析的来源字段，保留读前、BM 返回后与输出前的三次批准和正文复核。Router 把同一次授权读取的解析结果传给 Wiki 投影，Wiki 检查快照对象和内容一致后复用。直接章节读取继续自行解析。回归覆盖 CLI/MCP 共用的章节结果形状、对象或内容不一致拒绝、投影中途撤权、来源失效与旧笔记回退。

Windows Python 3.12 `ci/check.py` 全套 285 项，284 项通过，1 项因该卷无实际 8.3 短文件名跳过。`doctor` 和两篇样例校验通过。独立评审无必须修，评审建议新增的完整返回键集合断言已单独复测通过。日志 `runtime/py312-wiki-read-20261213.log`。本次是请求内复用，尚未接入发布期持久化派生数据或缩减全库授权校验。正式 A06 性能和 A12 Token 验收状态沿用前次结论。

主 Agent 用冻结 1,000 篇夹具在实际 KCE Gateway 与 BM MCP 会话复测一个热命中和一个无命中，各三次，均返回预期结果。热命中过程中 Wiki 投影阶段重复解析次数为零，Router 保留候选解析，KCE 仍执行批准复核。热样本耗时约 1.27–1.54 秒。输入与源码在诊断前后字节一致，回执 `runtime/kce014/windows-wiki-read-slice-20261213.json`。该双题诊断只验证执行路径和解析次数，不能推断整体加速或替代正式 p95。

### ADR-051 首批发布预编译

实际发布权威会从已审候选字节确定性编译 Quick、全文排序词项及 Detail/Evidence 独有词项。派生文件有大小上限，保存在现有私有审核候选目录。激活前回读文件，并再次核对当前正文和来源。批准记录原子激活时登记派生文件 SHA-256，撤权和删除时清除当前引用。派生写失败或期间正文变化时隔离该版本。章节异常或过大时仍可走原授权读取，经测试可在下一版本正常补入编译产物。原 1,000 条不含派生字段的冻结批准记录可由新 Schema 原字节验证。

本次独立评审无必须修问题。发布和格式回归覆盖版本绑定、索引未完成时无引用、派生写失败、临界写入时正文变化、撤权、历史文件保留和兼容读取。线上检索入口尚未消费该派生文件，A06/A12 和 G2 状态沿用。

真实 Basic Memory 1.0.0、Windows Python 3.12 合成发布首跑发现，含摘要的长文件名使原子安装临时路径达到 275 字符并触发写入失败，批准留在隔离状态。改用唯一候选目录内的 `wiki-projection.json` 后，临时路径缩至 210 字符，内容完整性仍由批准记录的 SHA-256 绑定。新独立夹具中，官方规范化、索引、批准回读及真实撤权均通过。同名不同字节也实测拒绝激活并保留现场。通过回执 `runtime/kce014/live-publish-wiki-6f0c901ee38f/report.json`，首次现场 `runtime/kce014/live-publish-wiki-f375a9927c94/` 保留。

两次 Windows 全量回归原始日志均保留。首轮 293 项中，1 项目录重命名被系统拒绝、1 项缺 8.3 短名跳过，重命名单项复跑通过。第二次全量回归 295 项中 294 项通过、1 项跳过，`doctor` 和两篇样例通过。最终短文件名改动另跑发布及格式定向回归 10 项和同名冲突回归 1 项，全部通过。全量日志分别为 `runtime/py312-wiki-publish-ci-20261213.log` 和 `runtime/py312-wiki-publish-ci-rerun-20261213.log`。

### ADR-051 隔离版派生读取

同一次现有授权读取携带当前候选的派生引用。受控读取器验证有界文件、完整 SHA-256 和域、正文版本、授权 epoch 及固定来源。Router 用全文派生词项计算现有相关性，已审非空 Quick 跳过重复章节切片。旧批准无派生引用时沿用原读取，显式深读仍走正文。文件缺失、被替换或绑定校验失败时拒绝该派生读取，最终批准和正文复核保留。默认 Harness 未注入读取器，未改变正式部署安全边界。

Windows Python 3.12 上，真实 Basic Memory 1.0.0 的新合成域经官方规范化、索引与回读后，普通与投影 Quick 结果逐字段一致。投影读取无需再次切片，替换字节后拒绝返回，撤权后原引用失效。回执 `runtime/kce014/live-read-wiki-47e957eed1b7/report.json`。主 Agent 定向回归 11 项通过，覆盖三次批准查询数量不增、来源在派生读取后撤回、失效派生拒绝及旧记录回退。独立评审无必须修问题。正式端到端性能、真实 lazy Token 和 Windows 保护边界仍待验证，G2 未放行。

Windows 全量首轮 304 项中有 1 项准备阶段无法取得 OS 身份、1 项因卷无实际 8.3 短文件名跳过。身份失败项单独复跑通过，随后串行全量重跑 303 项通过、1 项跳过，`doctor` 和两篇样例校验通过。日志 `runtime/py312-wiki-projection-read-ci-20261213.log`、`runtime/py312-wiki-projection-read-ci-rerun-20261213.log`。

### A06 受保护快照与路径枚举诊断

同一知识读取中，对字节完全一致的 Markdown 复用首次解析的 YAML。每次仍检查真实路径、原始字节摘要、当前 Schema 和批准状态。定向测试证实解析一次、Schema 校验三次。BM 返回后收紧 Schema 时，即使正文未变亦拒绝输出。

Windows 合成目录的独立对照用每档 12 次、每次两遍。1,000 条记录时，现有路径检查 p50 约 2,515 ms，新鲜目录枚举约 87 ms。实际新增、删除、改名、大小写变更和目录 junction 均能从新枚举观测。旧 `DirEntry` 会缓存，所得元数据也未提供可复用的文件身份。原地重解析变化及路径竞态尚未验证，批量枚举没有替换正式读路径。回执 `runtime/kce014/a06-windows-directory-3c8490e7dc37/report.json`。

同一物理机的 Docker Linux 实验以非 root、断网、只读命名卷运行，实际写入拒绝。使用冻结 1,000 篇笔记，保留现有授权和正文复核，比较原路径与复用只读快照路径证明。源码和 Schema 放到容器本地临时卷后，`hot-01` 三次由约 1.24–2.01 秒到 0.60–1.14 秒，`no-answer-01` 由 2.06–4.61 秒到 1.18–1.77 秒，结果与标注一致。Windows 文件绑定上的首轮较慢，两个批次独立保留。实验只覆盖两题，Docker 只读卷及无并行写入条件限本试验，不能代替 Windows 正式安全或 A06 p95。回执 `runtime/kce014/a06-readonly-snapshot-local-source-20261213.log`。

Windows Basic Memory 1.0.0 公开 API 实验复制并逐 SHA 校验 1,000 篇冻结合成笔记。已索引时，低层无命中搜索中位数 33.62 ms，全目录状态检查 2,716.18 ms。未索引、待更新两种场景也返回成功空列表，唯有项目状态分别返回 `never_indexed` 和 `pending`。官方完成增量索引后，新内容可命中。结论是低层搜索可用于受控快路，但不能独立证明空结果成立。正式适配器仍保留其索引检查。回执 `runtime/kce014/a06-bm-status-1cecf1915b8b/report.json`，SHA-256 `a6b3e90c4e39d702063857121c50f2b676b9fe126ebf21a8f6cd0eee1ba2865d`。

Windows 原正式入口再次跑完 1,000 篇、33 道固定任务和三轮。热 p95 依次为 2540.67、1656.27、1759.62 ms，全量 p95 为 3550.07、3384.30、2487.42 ms。99 行独立复算一致，原排序保持，冻结文件、源码和控制未变，启动观测库有 100 条种子及 440 条既有事件。A06 性能仍失败。回执 `runtime/kce014/authority-full-eval-20261212T192634/benchmark-windows312-a06-path-20261213.json`，SHA-256 `ffcc5f3b0cea96baa6db3e10b59038a9f9ea38eec37ce30c9532fffc9bd2d58e`。

在独立 Linux 只读快照上，叠加公开 BM 搜索和索引验证的两题试验启动、结束时均用官方状态接口核对 1,000 文件 SHA 集合、索引实体数、`idle` 和全部阶段无待索引项；两条查询的原始 BM 候选也与旧入口一致。`hot-01` 三次 310–593 ms，`no-answer-01` 三次 76–89 ms。只读卷与无写入假设依然限该隔离试验，正式路径未切换。回执 `runtime/kce014/a06-readonly-index-bound-20261213.log`。

同一物理机扩展隔离试验到完整冻结 1,000 篇、33 道固定任务和三轮。先比对 33 道任务的公开 BM 原始候选，各轮的最终知识 ID、revision 和章节 SHA 共 99 条均与旧入口逐项一致。主 Agent 按冻结任务的 `heat_group` 复算，包含原试验输出按 `hot-` 命名漏计的 `multi-candidate`。热 p95 为 393.59、406.97、410.83 ms，全量 p95 为 393.59、405.45、406.38 ms。隔离试验三轮均低于既有数值门槛。实验依靠固定的只读知识卷、受控的临时 BM profile，以及开始和结束两次完整索引验证，仍缺正式发布代际切换、并发撤权、索引代际丢失与 Windows 权限边界验收。正式 Windows A06 保持失败。原始 99 行在 `runtime/kce014/a06-readonly-index-bound-full-20261213.log`，修正热分组后的独立回执 `runtime/kce014/a06-readonly-index-bound-full-verified-20261213.json`。

### A06 快路代际交接负例

在实际 Docker Linux 隔离环境由两种非 root 身份分别发布和查询。读身份针对当前指针、已发布正文、目录和文件模式的六个写入动作均被 OS 拒绝。发布身份在读请求的屏障内原子切换指针，查询复核拒绝旧代际并可读取新代际，旧文件留存。9 项通过。容器断网且根只读，root 仅用于合成夹具初始化；回执 `runtime/kce014/a06-protected-generation-two-uid-20261213.log`。这一试验只证明 Linux 角色和指针边界，不代表 Windows 启用条件。

[合成代际门禁探针](evidence/kce014_a06_generation_gate.py)在真实 `PublicationAuthority` 与 `HarnessGateway.call` 中注入代际校验和异步屏障。主 Agent 独立重跑 24 项通过。在途换版、正文候选撤权、空结果索引失效及重启后旧证明均以预期 `CONFLICT` 在指定阶段拒绝，响应无 `data`。重新校验后读取的 ID、revision、正文摘要与授权 epoch 均属于当前版本，撤权内容继续排除。索引身份及 FileBackend 为合成实现，正式快路、真实发送边界和新的正式 p95 未验。回执 `runtime/kce014/a06-generation-gate-aeb50e767f18/report.json`，SHA-256 `f4813b19f722aeb4f3268c33ee49c691b0f0f6d83787868aedb3b519a11bbbb2`。

Windows Python 3.12 与 Basic Memory 1.0.0 的官方索引和 MCP 查询在独立单笔记夹具完成 7 个真实新进程阶段，11 项通过。未索引、派生库缺失和无效派生库均返回 `UNAVAILABLE`。健康索引及重启后正常无命中返回空列表，官方重建与再次重启后命中恢复，原 Markdown 字节不变。主 Agent 核对 7 个进程原始回执并在另一合成目录独立复测无效派生库，启动阶段命中及无命中均拒绝。回执 `runtime/kce014/a06-index-lifecycle-e626ef228518/report.json`，SHA-256 `b5979431a19c114073b2afd3f415a441deff8cf8f956bce93b601477520c6d10`。实际 BM 故障和模拟 Gateway 票据是两组证据，仍需在受保护发布入口联测，G2 未放行。

### A06 发布代际同链联测

主 Agent 使用项目实际 MCP SDK 2.3.0 的 `CallToolResult` 包装，重跑合成代际门禁 24 项。逐条核对结构字段、文本内 JSON 与 `is_error`。在途失效被拒绝后，协议结果的两种表示均无 `data`。该试验认证到 MCP 响应对象序列化，stdio 写入与远端收到响应的时间边界尚未验证。回执 `runtime/kce014/a06-sdk-result-generation-5d20c93cc9c8/report.json`，SHA-256 `87cee54203295f3b3262ec740eddaba88a1b3b835eb316dac982b2312e51cfd1`。

[真实依赖联测脚本](evidence/kce014_a06_live_generation.py)在断网、根只读的 Linux 容器内使用冻结的 1,000 篇笔记。发布身份 UID 10003 原子切换实验指针，查询身份 UID 10002 通过 Basic Memory 1.0.0 公开搜索和 MCP 正文读取进入实际 KCE Gateway。18 项通过。读取身份写指针遭 OS 拒绝；搜索完成后、Gateway 返回前发生换版或撤销时，拒绝在途结果且不返回 `data`。实际关闭 HTTP 客户端后，在途空结果被丢弃，新客户端也不能使用原证明。通过官方状态接口重新核对 1,000 篇索引文件、摘要和就绪状态后，热题 ID 和空结果恢复；实验共完成四次全量核验。控制撤销由实验门禁模拟，未改变冻结批准源。客户端重连、BM 服务重启和索引损坏是不同验证场景。该回执覆盖重连和 Gateway 返回，正式发布入口、对外发送边界及目标环境 A06 性能仍需验收。回执 `runtime/kce014/a06-live-generation-5e4da5708c8b/report.json`，SHA-256 `07ffa78186e57698b6e43e93e77c70b5abb1e61e8fec205555350d03ff8dd8fb`。

### A06 MCP 响应发送边界

[stdio 探针](evidence/kce014_a06_stdio_boundary.py)使用 Windows Python 3.12、MCP SDK 2.3.0 的真实 stdin/stdout 子进程、真实 `PublicationAuthority.revoke` 和合成正文后端。撤权在 Gateway 最终检查前完成时，外部客户端收到 `FORBIDDEN`，无 `data`。将相同撤权动作放在 Gateway 已生成成功结果、SDK 工具处理尚未返回的位置，客户端仍收到含 `data` 的旧响应，随后同一 ID 的新读取被拒绝。两次实验均检查撤权已持久化，且客户端收到的结构与文本一致。这证明 Gateway 返回为界的检查覆盖不了随后发生的撤权。回执 `runtime/kce014/a06-stdio-boundary-main.json`，SHA-256 `d1f8eecc08d66883a4e833257755b8a9052996b00e39ff3ecc2c3b5e4401b86f`。

[有界提交探针](evidence/kce014_a06_stdio_commit.py)在相同 Windows Python 3.12 和 MCP SDK 2.3.0 上接入一槽实验队列，使用真实 Gateway、批准撤权和 JSON-RPC stdio 子进程，独立复跑六种串行场景通过。队列接收成功响应前撤权，热命中和空结果均拒绝且无 `data`。入队后撤权，先前已提交的响应可送达，后续读取拒绝。人为填满队列时，热命中和空结果都未进入队列，撤权在协调锁外完成。每个子进程退出 0，凭证和夹具均清理。该试验使用同进程协调锁、人工暂停队列消费，目标跨进程部署与实际 OS stdout 管道拥塞未验。回执 `runtime/kce014/a06-stdio-commit-main-20261214.log`，SHA-256 `12bb2c86f18606e52fa2406c157331853fdf9f567d26a56ead77851a764bb00c`。

[Windows 协调锁探针](evidence/kce014_a06_windows_commit_lock.py)使用 Python 3.12 本地文件与 `msvcrt.locking`。两个进程用只读句柄对相同字节加非阻塞锁，持锁期间另一进程被拒绝。主动解锁或强制结束本次合成持锁进程后，另一进程均能重新取得锁，文件字节未改变。两个进程使用同一个 Windows 账号。部署时的独立身份、ACL、文件替换保护及文件系统边界仍需另验。回执 `runtime/kce014/a06-windows-commit-lock-20261214.json`，SHA-256 `6c4bec266c2c4467578ec6b89fc57f3797222c2b201e71761f6b4b4d7307c4ae`。

[Linux 双身份协调锁探针](evidence/kce014_a06_linux_commit_lock.py)本次未启动容器。Docker Linux Engine 两次 `_ping` 返回 HTTP 500，Docker Desktop 的正常重启在停止阶段超时。引擎错误保存在 `runtime/kce014/a06-linux-commit-lock-20261214-engine-error.log`。Linux 双身份锁、禁止替换与进程退出释放仍无本轮通过证据。

[正式启动器与 BM 联测](evidence/kce014_a06_public_launcher_live.py)使用 Windows Python 3.12.10、MCP SDK 2.3.0 和 BM 1.0.0，在冻结千篇夹具的独立副本上通过 8 项。实际 `python -I scripts/kce-mcp.py` 的工具 schema、热命中、正常空结果及批准 Quick 读取符合预期。额外参数和未公开发布工具返回预期拒绝且无 `data`。原始夹具和副本的冻结正文、批准记录、政策及部署配置均保持原哈希。无效部署启动返回 5，stdout 无协议数据。最终适配回执 `runtime/kce014/a06-public-launcher-final-20261214.log`，SHA-256 `6827ac332656db59ad2f517f20fa93cd50781502b0b74684f9d6fa3a8e04850c`。

[公开低层 SDK 对照](evidence/kce014_a06_public_stdio.py)在最终版本独立复跑两种协议。Legacy 的 12 组中 8 组完整一致，3 组错误码一致，普通意外异常使用通用工具错误。Modern 的 8 组完整一致，覆盖能力发现、工具列表、成功调用、策略拒绝、显式 `MCPError`、两个空列表及缺少过滤条件的订阅拒绝。四个服务进程均退出 0。实际长连接订阅的取消及背压仍需验证。Legacy 回执 `runtime/kce014/a06-public-stdio-legacy-main-20261214.log`，SHA-256 `05687950ee171ff1aebd698ee1b374735262e665501faf4a3f4905c9ccb2f707`。Modern 回执 `runtime/kce014/a06-public-stdio-modern-main-20261214.log`，SHA-256 `4701e117b379a816a551155e345c84c9661fca8e3233182b918a87dca792176b`。

Windows Python 3.12 的早期 BM 生命周期与 Gateway 联测两轮均未完成七阶段。第二轮在未索引时实际 BM 会话未开放，`UNAVAILABLE` 发生在入口之前。健康阶段查询成功，但合成热题未返回预期 ID；关闭真实 BM stdio 会话以后，Gateway 对热题和无命中词均返 `UNAVAILABLE` 且无 `data`。重启阶段 BM 会话未打开，脚本处理该结果时中断，尚未执行这一轮的索引损坏与恢复。该版手工组装真实 Gateway，正式启动器另有 `backend.ready()`。原始回执 `runtime/kce014/a06-gateway-lifecycle-47b757d01e67/report.json`，SHA-256 `41cbbfc170564c19ed785c805547f81420ce967ba2f2207227b328fa099ccce4`。

[Linux 冻结卷生命周期探针](evidence/kce014_a06_gateway_lifecycle.py)使用正式 `load_gateway`、实际 BM 1.0.0 和 `backend.ready()` 顺序。冻结的 1,000 篇 Markdown 和种子卷只读，故障注入限定在临时派生索引。单次复跑完成六个独立进程阶段，十项检查通过。派生库缺失在就绪检查拒绝，派生库损坏在建立连接时拒绝。重建前后各做两次启动，四个健康阶段均返回同一热题 ID、版本、章节摘要及正常空结果。关闭每个真实 BM stdio 会话后，两类查询均返回 `UNAVAILABLE` 且无 `data`。公开索引重建实际耗时 261.43 秒，超过首轮 180 秒上限。900 秒是隔离探针的恢复上限，正式查询预算沿用现有设置。复跑后源文件摘要不变，健康派生库和注入的损坏文件均保留。成功回执 `runtime/kce014/a06-gateway-lifecycle-linux-index900.log`，SHA-256 `e204e5b3ac0b097a894224a27adda385250baa62492bfc308b47955e8cd59037`。失败回执 `runtime/kce014/a06-gateway-lifecycle-linux-index180-failed.log`，SHA-256 `5de4ed3c7f62d315946fd43f4a86732c5841755345d6abd99f43353de1ffe598`。此试验沿用完整校验，正式代际快路和 A06 性能仍未验收。

### 2026-12-17 跨进程协调锁与公开 SDK 有界提交接入

将预置跨进程协调锁（`.knowledge/commit.lock`）与单槽有界提交输出流（`BoundedCommitStream`）正式接入核心发布写入与公开 MCP stdio 适配：
- `PublicationAuthority.bootstrap` 预置 `.knowledge/commit.lock`，`PublicationAuthority._save` 在替换 `.knowledge/publications.json` 时同步获取 `commit_lock`；若协调文件被替换为目录或链接则拒绝（`FORBIDDEN`），`required=True` 时缺失则拒绝（`UNAVAILABLE`）。
- `HarnessGateway.commit_guard()` 绑定部署策略摘要、控制面戳记（`PublicationAuthority.commit_stamp`）与跨进程 `commit_lock`；`harness_mcp.run_stdio_streams` / `run_stdio` 在响应进入单槽有界队列前于协调锁内复核戳记与队列容量，不持锁等待下游 I/O。
- 在本机 `runtime/g0/venv`（Windows Python 3.13.14）运行定向回归 `tests/test_mcp_commit_stream.py` 7 项全部通过（覆盖缺失/目录拒绝、跨进程互斥与退出释放、入队前撤权 `CONFLICT` 且无 `data`、下游背压队列满 `UNAVAILABLE` 且不阻塞管理员撤权、任务取消清理、真实 OS stdio 子进程读写与锁释放，以及 Modern `2026-07-28` 长连接 `subscriptions/listen` 确认、活跃期 `kb_read` 与 `notifications/cancelled` 取消）。
- 公开低层 SDK 对照 `docs/evidence/kce014_a06_public_stdio.py`（Legacy 与 `--modern`）复跑通过；修复无 `request_id` 合成 stub 响应的注册边界。
- 在断网只读挂载的 `python:3.13-slim` 容器运行 `docs/evidence/kce014_a06_linux_commit_lock.py` 通过，验证双 UID（10002/10003）只读句柄互斥、不可改名替换与进程退出释放。
- 最终全量 `ci/check.py` 共 312 项测试（311 通过、1 项因卷无 8.3 短文件名跳过），`doctor` 与 `kb validate` 通过。
- 在冻结夹具 `runtime/kce014/authority-full-eval-20261205T142339`（Python 3.13.14、`BoundedCommitStream` 与 `commit_lock` 接入后）复跑 1,000 篇 / 33 任务三轮真实 stdio 基准（phase `full-commit-20261217`）：hot p95 为 `499.27 / 484.62 / 499.33 ms`（门槛 ≤500 ms），full p95 为 `738.82 / 764.25 / 750.37 ms`（门槛 ≤1500 ms），`ranking_not_lower=true`、`input_unchanged=true`、`code_unchanged=true`、`A06_performance_subcheck="Pass"`；报告 `runtime/kce014/authority-full-eval-20261205T142339/benchmark-full-commit-20261217.json` SHA-256 `849cbb72393910f995ba2f0426f0a9515aa78054d68354f69e5b1ee2fb63e5ee`。
- 2026-12-18 运行 [A12 真实模型 Token 对照](evidence/kce014_a12_benchmark.py)第 1 轮（封存 Codex CLI 0.174、33 题、`many` 100 工具 + `kce` 6 工具、`full` vs `--enable code_mode_tool_search`）：`full` 组 33/33 正确（`accuracy=1.0`，`median_input_tokens=71,484`，`median_elapsed_s=23.119s`）；`lazy` 组 30/33 正确（`accuracy=0.9091`，`median_input_tokens=72,123`，`median_elapsed_s=23.086s`）。真实可见 Token 下降 `-0.89%`（不降反增），准确率下降 `9.09pp`，均未达 A12 门槛（≥30% 下降、≤5pp 质量降幅），A12 记为 **Fail**（原始数据 `runtime/kce014/a12-benchmark-20261218/round-1-rows.jsonl` 与 `round-1-summary.json`）；因第 1 轮已明确不达标，未继续消耗额度跑第 2/3 轮。用户 2026-12-18 拍板采纳 [ADR-057](19-ADR.md#adr-057--accepted-design2026-12-18v01-固定-recommendation_only-且不放宽-a12-门槛)：v0.1 固定 `recommendation_only`、不宣称省 Token、不放宽 A12 门槛，待原生 Harness 延迟加载就绪后再行复测。
- 剩余未验/外部阻塞：跨 Harness 模型实测（Claude/DeepSeek/Gemini）、A02 Obsidian UI 往返与 A17 双物理机冲突；**G2 仍未放行**。按用户 2026-12-18 明确拍板，保留 G2 未放行标记，先行离线开发 P1/P2（`KCE-015`–`KCE-019`）合成代码与确定性测试。

## KCE-015 离线合成 Lineage 周报与影响分析

F11 / A15 的离线合成实现与确定性验证见 [KCE-015 证据](evidence/KCE-015.md) 与 [ADR-052](19-ADR.md#adr-052--accepted-design--offline-synthetic-implementation2026-12-18kce-015-单域-sqlite-邻接血缘与幂等周报)：
- 新增 `migrations/002_lineage.sql` 与 `packages/kce_core/lineage/`（`LineageStore`、`run_weekly_lineage`、`markdown_lineage_report`），并在 `packages/kce_core/cli.py` 开放受控管理子命令 `kce job run --kind lineage [--week YYYY-Www] [--as-of YYYY-MM-DD] [--format json|markdown] [--require-git]`（`evolution`/`wiki` 当前返回 `UNSUPPORTED`，不向 MCP 模型工具暴露）。
- 使用本域 `runtime_root/lineage.sqlite3`（WAL、`application_id=0x4B43454C`、`schema_version=1`、`deployment` 域绑定）保存 `job_runs`、`lineage_nodes`、`relation_edges` 邻接表与去重 `lineage_recommendations`，不引入图数据库，不修改 `observatory.sqlite3`、Basic Memory DB 或知识/能力正文。
- 固定知识与能力快照（存在 `.git` 时验证顶层与干净工作树并记录 `HEAD` 与 `git diff`，非 Git 目录显式标注 `content-snapshot-not-git-commit` 且隔离父仓库 `.git`）；覆盖 `SRC -> Wiki -> Skill -> Workflow` 显式依赖链与确定性规则候选边（`inferred:body_mention` / `inferred:source_ref_match`，标为 `confidence_kind="candidate"`、`causal_proof=false`），检测缺失、重复 ID、撤权/弃用依赖、版本/哈希/权威不一致、循环、过期 `review_after`、`contradicts` 冲突与孤立知识；按风险、同域可选热度（故障降级、错域 `FORBIDDEN`）与影响广度排序并输出 `reports/lineage/YYYY-Www.md`（无正文/秘密泄漏，已存周报走 `output_sha256` CAS 校验）。
- 同步 `PublicationAuthority.revoke()` 与 `KnowledgeAdapter.read()`（A11）不被周报阻塞，且分析前后校验 `commit_stamp`；重复运行同周期同输入严格幂等复用、零重复建议、零自动发布。
- 本机 `runtime/g0/venv`（Python 3.13.14）运行 `tests/test_lineage.py` 11 项全部通过；全量 `ci/check.py` 共 323 项（322 通过、1 项因本机卷无 8.3 短文件名按原设计跳过），`doctor` 与 `kb validate` 通过。
- 限制与门禁：**G2 仍未放行**；本轮仅限本地离线合成代码与确定性测试，未接入真实业务资料、云模型或调度守护进程（留 KCE-017），A15 生产上线仍受 G2/G3 门禁约束。

## KCE-016 离线合成 Skill Evolution 候选、确定性 Eval 与回滚

F12 / A16 的离线合成实现与确定性验证见 [KCE-016 证据](evidence/KCE-016.md) 与 [ADR-053](19-ADR.md#adr-053--accepted-design--offline-synthetic-implementation2026-12-18kce-016-单域-sqlite-能力演进确定性-eval-与已验锁回滚)：
- 新增 `migrations/003_evolution.sql`、`specs/eval-case.schema.json`、`packages/kce_core/_job_utils.py` 与 `packages/kce_core/evolution/`（`EvolutionStore`、`run_weekly_evolution`、`evaluate_candidate`、`bootstrap_capability_review`、`review_candidate`、`record_verified_deployment_anchor`、`publish_candidate`、`rollback_capability`），并在 `packages/kce_core/cli.py` 开放 `kce job run --kind evolution` 与隔离审核子命令 `scripts/kce-reviewer.py evo-list|evo-approve|evo-reject|evo-publish|evo-rollback`（不向 MCP 模型工具暴露）。
- 在本域 `runtime_root/evolution.sqlite3`（WAL、`application_id=0x4B434545`、`schema_version=1`、`deployment` 域绑定）中按 `(capability_id, version, harness, task_type)` 聚合周指标；有效样本 `< 10` 标为 `observation_only=true`，严格区分工具执行成功与任务成功；周报仅产候选与差异，绝不自动修改已审能力或锁。
- 确定性 Eval 在独立隔离目录拒绝版本不递进、依赖权限闭包越权、恶意指令、`must_not` 违例及质量退化；无授权模型环境显式标为 `model_eval.status="not_tested"`。人工 OS 审核批准后方可发布并更新 `CHANGELOG.md` 与校验锁定部署，失败自动恢复基线；回滚按已验基线锚点幂等恢复旧版能力与锁，不覆盖手工 `AGENTS.md`。
- 本机 `runtime/g0/venv`（Python 3.13.14）运行 `tests/test_evolution.py` 7 项全部通过；全量 `ci/check.py` 共 330 项（329 通过、1 项因本机卷无 8.3 短文件名按原设计跳过），`doctor` 与 `kb validate` 通过。
- 限制与门禁：**G2 仍未放行**；本轮仅限本地离线合成代码与确定性测试，真实模型盲评与生产部署仍受 G2/G3 门禁约束。

## KCE-017 离线合成周治理调度、幂等锁与增量 Wiki 维护

A15 / A16 周治理调度与增量维护的离线合成实现见 [KCE-017 证据](evidence/KCE-017.md) 与 [ADR-054](19-ADR.md#adr-054--accepted-design--offline-synthetic-implementation2026-12-18kce-017-无守护周治理调度原子作业锁与只读-awr-降级)：
- 新增 `migrations/004_scheduler.sql`、`packages/kce_core/adapters/awr.py` 与 `packages/kce_core/scheduler/`（`acquire_job_lock`、`SchedulerStore`、`run_weekly_wiki_maintenance`、`run_scheduled_job`、`run_weekly_governance`），并在 `packages/kce_core/cli.py` 开放 `kce job run --kind wiki|weekly [--backfill-weeks N]`（供外部 Task Scheduler/cron 调用，不引入常驻守护进程或第二任务引擎，不向 MCP 暴露）。
- 在本域 `runtime_root/scheduler.sqlite3`（WAL、`application_id=0x4B434553`、`deployment` 域绑定）记录调度运行与去重 Wiki 维护候选；原子目录锁拒绝并发/重复执行且不静默抢占；仅对 `UNAVAILABLE` 执行最多 3 次指数退避重试，安全/冲突错误首次即失败关闭并保留既有有效报告。
- 增量 Wiki 维护检测 `stale_source`、`expired_review`、`oversized_wiki`、`missing_sections`，仅产草稿候选与脱敏周报 `reports/wiki/YYYY-Www.md`（CAS 防篡改，A11 撤权非阻塞）；为 `lineage`/`evolution` 补齐 `max_bucket` 基线界定，确保多周离线补跑重跑完全幂等；可选只读 `AWRAdapter` 仅读取 opaque `work_ref`，拒绝跨域并在 AWR 不可用时安全降级、不复制任务状态。
- 本机 `runtime/g0/venv`（Python 3.13.14）运行 `tests/test_scheduler.py` 4 项全部通过；全量 `ci/check.py` 共 334 项（333 通过、1 项因本机卷无 8.3 短文件名按原设计跳过），`doctor` 与 `kb validate` 通过。
- 限制与门禁：**G2 仍未放行**；本轮仅限本地离线合成代码与确定性测试，未配置真实定时任务或接入真实业务资料。

## KCE-018 离线合成企业身份、文档级 ACL 与审计链准备（未授权生产）

A18 离线合成设计与可独立验证准备见 [KCE-018 证据](evidence/KCE-018.md) 与 [ADR-055](19-ADR.md#adr-055--accepted-design--offline-synthetic-preparation2026-12-18kce-018-离线合成企业-ssoacl防篡改审计链与未授权门禁)：
- 新增 `migrations/005_enterprise.sql` 与 `packages/kce_core/enterprise/`（`EnterpriseStore`、`EnterpriseAuthVerifier`、`issue_synthetic_token`、`EnterpriseAccessController`、`build_enterprise_readiness_report`）。
- 在本域隔离 `runtime_root/enterprise.sqlite3`（WAL、`application_id=0x4B434550`、`deployment` 单例）实现合成 HS256 OIDC 验签（拒绝 `alg=none`、伪造/过期/跨域/已撤令牌）、默认拒绝文档级 ACL/RBAC/密级校验、即时撤权递增 `access_epoch`、模型出口与备份恢复门禁及 SHA-256 哈希链防篡改审计（拒绝原文/查询/秘密字段）。
- 本机 `runtime/g0/venv`（Python 3.13.14）运行 `tests/test_enterprise.py` 3 项全部通过；全量 `ci/check.py` 共 337 项（336 通过、1 项因本机卷无 8.3 短文件名按原设计跳过），`doctor` 与 `kb validate` 通过。
- 限制与门禁：**G2、G3、公司明确授权与独立安全评审均未放行**；未连接任何真实企业系统或资料，不将合成准备视为企业上线通过。

## KCE-019 离线合成 Observatory 只读 UI 与聚合分析

A19 离线合成实现与确定性验证见 [KCE-019 证据](evidence/KCE-019.md) 与 [ADR-056](19-ADR.md#adr-056--accepted-design--offline-synthetic-implementation2026-12-18kce-019-同源只读静态-observatory-ui-与默认关闭的最小中心同步)：
- 新增 `packages/kce_core/observatory/ui.py`（`build_ui_model`、`build_ui_model_safe`、`render_observatory_html`、`export_observatory_ui`、`prepare_center_sync_payload`）并在 `packages/kce_core/cli.py` 扩展 `kce report --format html`（零外链、零常驻服务、HTML 转义）。
- 直接复用 `build_report` 保证 UI 与 CLI 日/周报指标逐字段一致，显式展示 `feedback_coverage` 与 `Unknown (null)` 未知值，严格分离 `retrieved` 与 `applied`；跨域访问一律 `FORBIDDEN`，本域缺失/坏库降级为 `status="degraded"`；中心同步载荷默认关闭（`FORBIDDEN`），显式授权仅输出最小聚合计数、不含明细或正文。
- 本机 `runtime/g0/venv`（Python 3.13.14）运行 `tests/test_observatory_ui.py` 3 项全部通过；全量 `ci/check.py` 共 340 项（339 通过、1 项因本机卷无 8.3 短文件名按原设计跳过），`doctor` 与 `kb validate` 通过。
- 限制与门禁：**G2、G3 与企业生产授权均未放行**；本轮仅限离线合成代码与确定性验证，不自动部署或外发。

## KCE-P00 个人单域优先基线切换（ADR-058，2026-12-19）

按用户 2026-12-19 拍板落盘 [ADR-058](19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理)：
- **范围与冻结**：KCE v0.x 正式切换为个人单域优先（Personal-First）基线；`packages/kce_core/enterprise/`、`migrations/005_enterprise.sql`、KCE-018 及 A18/企业生产门禁标记为 Frozen / Deferred（保留代码、测试与历史证据，不删不维护，不阻塞个人版 `P-G1`/`P-G2`）。
- **治理与演进映射**：确定个人分层写入治理（L1 线索轻量写、L2 正式规则 `draft-only` + 一键批量审核）与 `KCE-P00`–`KCE-P03` 个人演进路线（派生 SQLite FTS5 + CJK bigram + 诚实拒答、分层写入减摩、只读 Prompt Hook + 轻量关联边），同步更新 [README.md](../README.md) 与 [16-DEVELOPMENT-ROADMAP.md](16-DEVELOPMENT-ROADMAP.md)。
- **回归验证**：本机 `runtime/g0/venv`（Python 3.13.14）执行 `ci/check.py` 退出码 `0`：共 340 项测试（339 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 89.03s），`doctor` 与 `kb validate` 均返回 `ok: true`；零代码破坏。

## KCE-P01 独立派生 SQLite FTS5 检索引擎与诚实拒答（2026-12-19）

`P-G1` 检索子项实施与对照证据见 [KCE-P01 证据](evidence/KCE-P01.md)：
- 新增 `packages/kce_core/derived_fts.py`（纯标准库 SQLite FTS5 + `fts5vocab`、CJK bigram + `wordness` 消噪 + 字段加权 BM25 + `alien_chars`/`outside_words` 诚实拒答 + 外部参考剪藏分离 + `domain_id`/`access_epoch`/`commit_stamp` 绑定）并接入 `packages/kce_core/router.py` 可选 `derived_fts` 参数（默认 `None` 保持兼容）。
- 新增 `tests/test_derived_fts.py` 8 项安全负向与正向测试全部通过；1,000 篇合成笔记 A/B 对照（`docs/evidence/kce_p01_bench.py`）：Top-1/Recall@5 从 `17/20` 提升至 `20/20`，对抗拒答 `10/10`（0 误引），热查询 p50 从 `244.24ms` 降至 `30.80ms`（p95 `274.49ms` ≤ 500ms）。
- 本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 348 项测试（347 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 98.14s），`doctor` 与 `kb validate` 均返回 `ok: true`。

## KCE-P02 个人分层写入治理与极简批量审核（2026-12-19）

`P-G1` 分层治理子项实施与证据见 [KCE-P02 证据](evidence/KCE-P02.md)：
- 新增 `packages/kce_core/personal_governance.py`（L1 线索轻量写 `inbox/notes/YYYY-MM-DD.md` + 7 类秘密形状拦截 + L2 草稿扫描与 diff + `review_draft_batch` CAS 批量审核与 FTS5 同步）并在 `packages/kce_core/cli.py` 开放受控 `python -I scripts/kce-reviewer.py batch-review`。
- 新增 `tests/test_personal_governance.py` 4 项安全负向与个人全闭环测试全部通过；本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 352 项测试（351 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 91.92s），`doctor` 与 `kb validate` 均返回 `ok: true`。`P-G1` 合成核心闭环全部达标。

## KCE-P03 只读轻量 Prompt Hook 与同库轻量关联边（2026-12-19）

`P-G2` 只读唤醒与联想子项实施与证据见 [KCE-P03 证据](evidence/KCE-P03.md)：
- 扩展 `packages/kce_core/derived_fts.py`（Schema v2）新增 `edges`/`names`/`cocite` 同库轻量关联边与一跳联想（过滤枢纽页 `degree>=12` 与未审/撤权页），并在 `packages/kce_core/router.py` 返回 `associated` 前逐条复核 `_grant()`。
- 新增 `packages/kce_core/prompt_hook.py`（纯只读 `evaluate_prompt_hook` + `format_hook_output`，零写权、噪音/代码/剪藏拦截、会话去重、不可信数据标签与异常静默降级）。
- 新增 `tests/test_prompt_hook_and_assoc.py` 5 项安全负向与正向测试全部通过；本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 357 项测试（356 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 95.94s），`doctor` 与 `kb validate` 均返回 `ok: true`。`P-G2` 离线合成子项全部通过（实机个人库长期盲评留后续实机体验阶段）。
- **BrainDock 对外品牌与两档可见性补充（2026-12-19）**：`pyproject.toml` 与 `README.md` 启用对外名 `braindock`（保留 `kce_core` 与 `kce` 兼容）；`packages/kce_core/personal_governance.py` 与 `packages/kce_core/router.py` 新增 `governance_mode="strict" | "draft_visible"` 开关及 `search_unreviewed_drafts`（独立 `draft_hints`、显式 `unreviewed_draft` 标签、自动拦截秘密形状与 `inbox/rejected/`），`tests/test_personal_governance.py` 增补负向与正向测试；全量 `ci/check.py` 共 **358 项测试（357 通过、1 跳过，耗时 96.99s）**，`doctor` 与 `kb validate` 均通过。

## KCE-P04 BrainDock 产品理念、3 个种子 Skill 与实机原子接线（2026-12-19）

见 [KCE-P04 证据](evidence/KCE-P04.md)：
- 留存 `docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md` 与 `examples/skills/braindock-{recall,capture,distill}.md`（3 个声明式薄 Skill，与 Harness 内置能力划清边界）。
- `packages/kce_core/harness.py` / `adapters/harness_mcp.py` / `scripts/kce-mcp.py` 接入受白名单控制的 `kb_clue` 原子工具及 `--derived-fts` / `--governance-mode` 启动参数；新增独立只读 Hook 启动器 `scripts/braindock-hook.py`（`python -I`、UTF-8 管道、零写权、异常静默返回 `{}`）。
- 新增 `tests/test_braindock_wiring.py` 2 项（含真实隔离 Hook 子进程验证）全部通过；本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 **360 项测试（359 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 99.14s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## KCE-P05 个人工作台一键初始化与四问过滤器 Skill 孵化闭环（2026-12-19）

见 [KCE-P05 证据](evidence/KCE-P05.md)：
- 新增 `packages/kce_core/personal_workspace.py`（`init_personal_workspace`）与 `packages/kce_core/skill_incubator.py`（`evaluate_four_question_filter` / `suggest_skill_candidates` / `propose_personal_skill`），并在 `packages/kce_core/cli.py` 开放 `braindock init`、`braindock skill candidates` 与 `braindock skill propose`。
- 新增 `tests/test_personal_iteration.py` 3 项安全负向与个人迭代全闭环测试全部通过；本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 **363 项测试（362 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 102.55s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## KCE-P06 外部 Skill 双模映射/防删库存档与换机一键恢复（2026-12-19）

见 [KCE-P06 证据](evidence/KCE-P06.md)：
- 新增 `packages/kce_core/external_skills.py`（`register_external_skill` / `list_external_skills` / `verify_and_restore_external_skills` / `restore_personal_workspace`）并在 `packages/kce_core/cli.py` 开放 `braindock skill register|list` 与 `braindock restore`。
- 支持 `reference` 链接映射与 `archived` 本地防删库存档（`capabilities/vendor/<id>/` 逐文件 SHA-256 锁定、秘密拦截、脚本默认禁用、篡改 fail-closed）。
- 新增 `tests/test_external_skills_and_restore.py` 3 项安全负向与上游删库/换机离线恢复测试全部通过；本机 `runtime/g0/venv`（Python 3.13.14）执行全量 `ci/check.py` 退出码 `0`：共 **366 项测试（365 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 100.44s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## DX 增强：零源码仓模块入口、`status` 体检与 `overview` 静态总览（2026-12-20）

见提交 `04b76bf` 与 `1e85d08`：
- 新增 `packages/kce_core/entrypoints/{mcp,hook,reviewer}.py`、`packages/kce_core/workspace_status.py`（`workspace_status` 与 `render_workspace_overview`），开放 `braindock status` 与 `braindock overview`（零常驻服务、无外链、HTML 严格转义、符号链接前置校验）。

## KCE-P07 / KCE-P08 / KCE-P09：交互式审核 TUI、可选语义向量插件槽位与 Harness 配置安全安装（2026-12-20）

见 [ADR-059](19-ADR.md#adr-059--accepted-design2026-12-20交互式审核-tui可选语义向量插件槽位与-harness-配置安全安装) 与独立证据 [KCE-P07](evidence/KCE-P07.md)、[KCE-P08](evidence/KCE-P08.md)、[KCE-P09](evidence/KCE-P09.md)：
- **KCE-P07**：`packages/kce_core/personal_governance.py` 新增 `format_colored_diff` 与 `interactive_review_drafts`，`cli.py` 开放 `review batch-review --interactive [--no-color]`；`tests/test_interactive_review.py` 5 项测试通过（覆盖非 TTY fail-closed、秘密强制拦截、审阅期间文件篡改 TOCTOU `CONFLICT`、EOF/非法输入与彩色 diff + `y/n/s/q` + FTS5 同步闭环）。
- **KCE-P08**：新增 `packages/kce_core/semantic_slot.py`（`EmbeddingProvider` 协议、`LocalCharNgramEmbeddingProvider`、`SemanticVectorIndex`、`inspect_semantic_readonly`）并接入 `KnowledgeRouter(..., semantic_index=None)` 与 `workspace_status`；`tests/test_semantic_slot.py` 4 项测试通过（覆盖云端默认 `FORBIDDEN`、跨域 `FORBIDDEN`、崩溃/NaN/错维/零向量/坏库降级 FTS5、硬拒答不绕过、同义救援与撤权即时失效）。
- **KCE-P09**：新增 `packages/kce_core/harness_config.py`（`build_harness_snippets`、`check_harness_config`、`install_harness_config`）并在 `cli.py` 开放 `braindock harness check/install`；`tests/test_harness_config.py` 3 项测试通过（覆盖缺 `-I`/坏路径/秘密检出、坏 JSON 拒写、默认 dry-run 零落盘及 `--apply` 保留既有服务 + `.bak` 备份 + 原子写入）。
- **全量回归**：本机 `runtime/g0/venv`（Python 3.13.14）执行 `ci/check.py` 退出码 `0`：共 **383 项测试（382 通过、1 项因本机卷无 8.3 短文件名按原设计跳过，耗时 110.37s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。
