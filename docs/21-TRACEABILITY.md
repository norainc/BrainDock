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
