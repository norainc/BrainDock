# 19 · Architecture Decision Records

状态 Accepted-design 表示产品设计取舍，不代表技术实施通过；Proposed 待 G0。后续每项修改新增 ADR，不覆盖历史理由。

## ADR-059 · Accepted-design（2026-12-20）：交互式审核 TUI、可选语义向量插件槽位与 Harness 配置安全安装

**背景与问题。** 在个人版 `v0.1.0`（`KCE-P00`–`KCE-P06`）完成后，日常落地仍存在三处高频体验痛点：
1. **L2 批量审核摩擦**：`batch-review` 仅支持 `--dry-run` 与显式 `--approve/--reject` 参数，缺少终端内逐条彩色 diff 预览与交互确认。
2. **纯词面同义词召回边界**：派生 SQLite FTS5 在词面匹配与诚实拒答上表现优秀，但对完全换词的同义表达（且不含库外生字/库外拉丁词）无法仅靠 BM25 召回；而直接强依赖向量库或云端 Embedding API 又会破坏“零依赖、本地优先、不静默联网”基线。
3. **Harness 配置手工拼接易错**：`braindock init`/`restore` 打印 JSON 片段供手工粘贴，用户容易漏写 `-I` 隔离参数或误覆盖既有其他 MCP 服务。

**决策。**
1. **交互式 `batch-review --interactive`（`KCE-P07`，`packages/kce_core/personal_governance.py`）**：
   - 纯标准库 ANSI 彩色 diff 渲染（支持 `--no-color` 与行数截断）与 `y/n/s/q` 交互流；UI 交互输出到 `stderr`，保持 `stdout` JSON 契约纯净。
   - 非 TTY 管道默认 fail-closed 拒绝（防自动化脚本误触发）；含秘密或校验失败草稿即使输入 `y` 也强制拦截；审批前增加实时 SHA-256 TOCTOU 复核，草稿在审阅期间被外部修改则报 `CONFLICT` 并跳过。
2. **可选语义向量插件槽位（`KCE-P08`，`packages/kce_core/semantic_slot.py`）**：
   - 默认关闭（`KnowledgeRouter(..., semantic_index=None)`），核心零新增第三方依赖；定义 `EmbeddingProvider` 协议与纯标准库确定性本地 `LocalCharNgramEmbeddingProvider`，方便用户按需接入本地 ONNX/Ollama 或经显式授权的外部适配器。
   - `is_cloud=True` 在未显式传入 `allow_cloud=True` 时一律 `FORBIDDEN`，杜绝静默云调用。
   - 派生向量库（`runtime/semantic_vectors.sqlite3`，WAL、`application_id=0x4B434556`）仅索引已批准且非外部剪藏的正式知识快照，绑定 `domain_id / provider_id / model_id / dimension / access_epoch / commit_stamp`。
   - **诚实拒答与降级不妥协**：硬拒答（`alien_chars`、`absent_latin > 0`、`reference_only`、`empty_index`）绝不被语义向量绕过；提供商崩溃、维度不匹配、NaN/Inf 或坏库时记录 `degraded: ["semantic_unavailable"]` 并无感降级回纯 FTS5；所有语义召回候选仍逐条过 `_grant()`、`review_after` 与末尾 `revalidate()`。
3. **Harness 配置安全校验与合并安装（`KCE-P09`，`packages/kce_core/harness_config.py`）**：
   - 开放 `braindock harness check` 与 `braindock harness install`：默认 `dry-run`（必须显式传 `--apply` 才写入），拒绝符号链接/坏 JSON，保留目标文件中所有其他 `mcpServers` 与字段，写入前生成 `.bak` 备份并走原子替换。

**替代方案、风险与回滚。** 替代方案包括引入 `rich`/`textual` 做重型 TUI 或捆绑 `chromadb`/`sentence-transformers`（均显著增加安装体积与跨平台脆弱性，故拒绝）。主要风险为本地字符 n-gram 向量对跨语种深层语义有限（设计为可插拔协议，后续用户可自行挂载本地模型适配器而不改核心）。回滚为不传 `--interactive`、保持 `semantic_index=None` 与不调用 `harness install --apply`，完全向后兼容。

## ADR-058 · Accepted-design（2026-12-19）：个人单域优先基线（Personal-First）、企业模块冻结与分层治理

**背景与问题。** 既有 KCE 设计同时覆盖个人单域与 P2 企业多租户/合规场景（SSO/OIDC、文档级 RBAC/ACL、防篡改哈希链审计、三角色无网容器、Windows 多账号部署、外部安全评审）。在当前个人单机演进阶段，这带来两类核心矛盾：
1. **治理与部署摩擦过高**：企业级隔离与多身份门禁显著抬高个人日常落地成本；独立 `reviewer` 逐条 `prepare -> sha256 -> approve` 流程在个人高频记录场景下偏重。
2. **检索与触发体验偏弱**：当前 `packages/kce_core/router.py` 依赖固定 Basic Memory 1.0.0 Top 30 候选窗口与英文词/中文单字集合覆盖率，存在窗口外冷知识漏召回、中文歧义噪声偏大、以及纯拉取模式下宿主模型易忽略调用 `kb_search` 的问题。

**决策（经用户 2026-12-19 拍板）。**
1. **产品基线收缩为个人单域优先（Personal-First）**：KCE v0.x 聚焦个人单机跨 Harness（Codex、Claude Code、DeepSeek Harness 等）的知识与能力优化引擎，核心壁垒保持为 Wiki 分层披露与预算控制、`CapabilityComposer` + APM 能力编排、三权威源解耦（Knowledge Git / Capability Git / AWR）与个人级防注入安全护栏。
2. **企业模块与企业门禁冻结归档（不删不维护）**：`packages/kce_core/enterprise/`、`migrations/005_enterprise.sql`、KCE-018 及路线图中的企业 SSO/RBAC/ACL/多租户/Windows 多账号与 G2/G3 企业合规放行项正式标记为 **Frozen / Deferred**。保留已有代码、确定性测试与历史证据，不再新增企业特性，也不将其作为个人版 MVP（`P-G1` / `P-G2`）的阻塞条件。
3. **采用个人分层写入治理（Tiered Personal Governance）**：
   - **L1 线索与日记层（`inbox/notes/`、`inbox/sessions/`）**：允许 Agent 通过受控 MCP 工具轻量写入单条线索或会话摘录（强制附来源/时间、长度上限、秘密形状拦截、仅追加或独立文件），绝不污染正式知识视图或规则置信度。
   - **L2 正式知识与规则层（`wiki/`、`principles/`、`experience/`）**：坚持 `draft-only` 红线，Agent 仅可生成草稿；面向个人提供极简交互式批量审核 CLI（集中展示 diff、来源与 sha256，支持一键 `approve / skip / reject` 与回滚），兼顾低摩擦与防 Prompt Injection 篡改规则。
4. **检索引擎与唤醒机制演进方向（沿用 [06-KNOWLEDGE-ROUTER.md](06-KNOWLEDGE-ROUTER.md) 独立派生 FTS 预留边界）**：
   - 规划引入独立派生 SQLite FTS5 索引（纯 Python 标准库、零新增第三方依赖、不修改 BM 内部 DB），仅从已批准正式快照构建，采用 CJK bigram + `fts5vocab` `wordness` 消噪 + 字段加权 BM25 + 本地确定性诚实拒答（库外生字、库外实词、外部参考剪藏分离）+ 同库轻量关联边（`wikilink`/`supersedes`/`cocite`）；批准/撤权随 `access_epoch` 同步失效。
   - 规划只读型轻量 Prompt Hook，走受控只读通道，仅在高置信命中时注入极短 `quick` 摘要与 `asset_id`，不向模型暴露裸 Vault 或写权限。

**保留的安全硬红线。** 三权威源边界不变；MCP 返回与外部剪藏均为不可信数据，知识不得覆盖系统指令；秘密不得入库；日志不记录完整 query 原文、正文、代码或凭证；默认纯本地确定性检索、不静默调用云模型；撤权与删除同步失效（fail-closed）；沿用 ADR-057 固定 `recommendation_only` 且不虚标 Token 节省。

**替代方案、风险与回滚。** 替代方案包括彻底物理删除 `enterprise/` 代码（丢弃已有离线合成成果，故采用软冻结）或允许 Agent 直接改写正式规则页（存在 Prompt Injection 篡改规则风险，故保留 L2 `draft-only` + 一键批量审核）。主要风险为 L1 线索噪声堆积（通过与 L2 正式视图严格隔离及按期归档缓解）与单机同账号隔离弱于多 OS 账号（明确个人版不宣称企业多用户隔离，接公司资料前须重新启用企业门禁）。回滚为将本 ADR 标记为 `Superseded` 并恢复既有企业门禁与默认检索开关。

## ADR-057 · Accepted-design（2026-12-18）：v0.1 固定 `recommendation_only` 且不放宽 A12 门槛

**背景与实测依据。** 2026-12-18 在封存 Codex CLI `0.174` 上运行 [A12 真实模型 Token 对照](evidence/kce014_a12_benchmark.py)第 1 轮（33 题、`many` 100 工具 + `kce` 6 工具、`full` vs `--enable code_mode_tool_search`）：
- `full` 组：`33/33` 正确（`accuracy=1.0`，`median_input_tokens=71,484`，`median_elapsed_s=23.119s`，`median_tool_calls=2`）。
- `lazy` 组：`30/33` 正确（`accuracy=0.9091`，`median_input_tokens=72,123`，`median_elapsed_s=23.086s`，`median_tool_calls=2`）。
- 实测结果：`token_reduction_pct=-0.89%`（不降反增），`accuracy_drop_pp=9.09`（3 题因仅读 `quick` 缺少深层线索）。原始数据保留于 `runtime/kce014/a12-benchmark-20261218/round-1-summary.json` 与 `round-1-rows.jsonl`，A12 保持 **Fail**。

**决策（经用户 2026-12-18 拍板）。**
1. **v0.1 固定 `composer.mode=recommendation_only`，不宣称省 Token**：遵守 `AGENTS.md` 硬约束（无法缩减模型工具 schema 时必须标注 `recommendation_only`，不得宣称省 Token），v0.1 对外定位为受控知识闭环、安全隔离与推荐模式功能预览，不启用代理执行通道。
2. **不放宽 A12 数值门槛、保留 Fail 现场与 G2 未放行标记**：A12 门槛继续保持真实模型可见知识+工具 Token 中位数下降 ≥30%、质量下降 ≤5pp（三轮配对）；不以离线估计或单轮数据替代。
3. **后续复测前置条件**：待目标原生 Harness（如新版 Codex/Claude/其他客户端）具备可验证的真实工具 schema 延迟加载机制后，先用单题低额度探针确认 `input_tokens` 显著下降且允许 `quick` 不足时按需深读 `detail`，再执行完整 3 轮对照复测。

**替代方案与代价。** 替代方案包括在 Codex 0.174 上继续消耗额度跑第 2/3 轮（已知该版本未缩减 100 工具 schema，属于无效消耗）或降低 A12 门槛强行放行（违反质量与诚信基线）；均未采用。代价是 v0.1 阶段不能宣称工具延迟加载带来 Token 节省。回退无破坏性：恢复复测只需按上述前置条件重新执行 `kce014_a12_benchmark.py`。

## ADR-056 · Accepted-design / offline synthetic implementation（2026-12-18）：KCE-019 同源只读静态 Observatory UI 与默认关闭的最小中心同步

**背景与约束。** `docs/07` 与 A19 要求 P2 Observatory UI 与 CLI 日/周报复用同一指标定义，显式展示覆盖率与 `null` 未知值、区分 `retrieved` 与 `applied`、执行脱敏与跨域拒绝，并在数据缺失/损坏时清晰降级；可选中心同步必须默认关闭、独立授权且仅含最小聚合字段；同时不引入额外常驻 Web 服务或外网 CDN，保持 G2/G3 未放行状态。

**决策。**
1. **单源指标复用（`packages/kce_core/observatory/ui.py`）**：`build_ui_model` 与 `kce report --format html` 直接调用 `build_report(store, period=..., day=...)`，在零外链静态 HTML 中同时渲染脱敏指标表与内嵌 `<script type="application/json" id="kce-observatory-data">`，保证 UI 与 CLI 指标逐项一致且零常驻服务。
2. **显式未知值、错域失败关闭与坏库降级**：所有 `None` 指标渲染为 `Unknown (null)` 而不强转为 0；`build_ui_model_safe` 对跨域访问仍强制返回 `FORBIDDEN`，仅对本域缺失或损坏的 `observatory.sqlite3` 降级为 `status="degraded"`。
3. **默认关闭的中心聚合载荷**：`prepare_center_sync_payload` 默认 `authorized=False` 直接拒绝（`FORBIDDEN`）；显式授权时仅导出域内最小聚合计数，不包含 `event_id`/`request_id`/`asset_id`/`work_ref` 或正文，且不自动外发。

**替代方案与代价。** 替代方案包括引入常驻前端/后端 Web 服务与外部 JS 图表库（增加攻击面、依赖与运维负担，且违反无默认常驻服务约束）或在 UI 层重算指标（易产生与 CLI 口径漂移）；均未采用。代价是当前为静态只读快照视图，交互式多租户中心看板留待 G2/G3 与企业授权后评估。回退为停用 `kce report --format html` 与 `kce_core.observatory.ui`，不影响既有事件库与 CLI JSON/Markdown 报告。

## ADR-055 · Accepted-design / offline synthetic preparation（2026-12-18）：KCE-018 离线合成企业 SSO/ACL/防篡改审计链与未授权门禁

**背景与约束。** `docs/13` 与 A18 要求 P2 在企业环境落实 SSO/OIDC、文档级 ACL、即时撤权、隔离审计、模型出口与备份恢复边界，且在 G2/G3 未放行与无公司授权时严禁连接任何真实企业系统或将个人合成测试冒充企业安全认证。

**决策。**
1. **单域隔离 `enterprise.sqlite3`（`migrations/005_enterprise.sql`）与防篡改哈希链审计**：使用独立单域 WAL 库（`application_id=0x4B434550`）存储单调 `access_epoch`、即时撤权表、文档级 ACL 与 `prev_hash -> entry_hash` SHA-256 链式 `audit_log`；拒绝附加自由字段/原文/查询，仅记录 64 位脱敏 `principal_hash`、动作、资源与决定，`verify_audit_chain()` 检测任意篡改或删除。
2. **默认拒绝的合成 OIDC 验签与多维访问控制**：`EnterpriseAuthVerifier` 强制校验 HS256 签名、签发者、受众、企业域、时间窗与即时撤权，拒绝 `alg=none` 与跨域令牌；`EnterpriseAccessController` 统一校验角色（`reader/contributor/reviewer/admin`）、文档白名单、密级、撤权状态、模型出口白名单及同域管理员备份/恢复权限。
3. **显式保留未授权生产门禁**：`build_enterprise_readiness_report` 强制输出 `enterprise_production_authorized=false`、`independent_security_review="pending"`、`g2_approved=false`、`g3_approved=false`、`real_company_data_connected=false`。

**替代方案与代价。** 替代方案包括引入外部 OIDC 客户端依赖直接对接远程 IdP（违反离线无新依赖与未获公司授权约束）或复用个人 `observatory.sqlite3`（违反企业审计与个人观测隔离原则）；均未采用。代价是生产接入仍需对接经公司安全评审批准的真实 IdP、OS/网络防火墙与独立审计归档。回退为停用 `kce_core.enterprise` 入口，不影响个人域运行。

## ADR-054 · Accepted-design / offline synthetic implementation（2026-12-18）：KCE-017 无守护周治理调度、原子作业锁与只读 AWR 降级

**背景与约束。** `docs/20` 与 `docs/12` 要求 P1 周治理复用 OS Task Scheduler/cron 等外部调度，不建设第二任务引擎或常驻守护进程；需要同域同作业锁、固定输入幂等、有限指数退避重试、离线补跑、增量 Wiki 草稿维护以及可选只读 AWR 适配（不可用时安全降级、不复制任务状态），同时维持 A11 同步撤权非阻塞与 G2 未放行状态。

**决策。**
1. **原子目录作业锁与独立 `scheduler.sqlite3`（`migrations/004_scheduler.sql`）**：在 `runtime_root/.job-locks/<job_kind>.lock` 使用原子目录锁（不静默抢占活动锁，拒绝符号链接），配合单域 WAL `scheduler.sqlite3`（`application_id=0x4B434553`）记录 `wiki_job_runs`、`wiki_candidates` 与 `schedule_runs`。
2. **有限重试与历史补跑严格幂等**：`run_scheduled_job` 仅对瞬态 `UNAVAILABLE` 执行最多 3 次指数退避重试，安全/冲突错误（`FORBIDDEN`/`CONFLICT`/`INVALID_ARGUMENT`）首次即失败关闭且保留历史有效报告；同时在 `LineageStore.latest_completed_job` 与 `EvolutionStore.latest_completed_job` 中支持 `max_bucket` 界定基线，确保离线补跑多个历史周期后再重跑完全幂等、不重复生成候选。
3. **增量 Wiki 草稿维护与可选只读 `AWRAdapter`**：`run_weekly_wiki_maintenance` 检测 `stale_source`、`expired_review`、`oversized_wiki` 与 `missing_sections`，校验前后 `commit_stamp`（不阻塞 A11 撤权），仅输出草稿候选与脱敏周报。`AWRAdapter` 仅调用公开 `awr status --json` 读取 opaque `work_ref`，拒绝跨域关联，AWR 不可用时降级为 `awr_status="unavailable"` 且 KCE 治理不受阻。

**替代方案与代价。** 替代方案包括在 KCE 内建常驻调度循环或解析 AWR 内部 SQLite/YAML 状态（违反“不建第二任务引擎/不复制 AWR 状态”边界）；均未采用。代价是生产周期触发仍需宿主配置 Task Scheduler/cron。回退为停用 `kce job run --kind wiki|weekly` 与 `kce_core.scheduler` 入口，保留既有数据不变。

## ADR-053 · Accepted-design / offline synthetic implementation（2026-12-18）：KCE-016 单域 SQLite 能力演进、确定性 Eval 与已验锁回滚

**背景与约束。** `docs/10` 与 A16 要求基于可追溯执行反馈每周生成能力演进候选，在独立目录执行确定性评测，拒绝权限扩大与质量退化，严格区分工具执行成功与任务成功，无人工审核禁止发布，并能基于已验 APM 锁恢复旧版本；同时延续 KCE-014/G2 未放行状态与不修改 `observatory.sqlite3`/`lineage.sqlite3` 约束。

**决策。**
1. **独立派生库 `evolution.sqlite3`（`migrations/003_evolution.sql`）与公共周任务工具 `packages/kce_core/_job_utils.py`**：复用独立单域 SQLite WAL 模式（`application_id=0x4B434545`、`schema_version=1`、`deployment` 单例），记录周报聚合组、去重演进候选、幂等 Eval 运行与部署/回滚锚点；抽取公共 Git/路径/周界校验到 `_job_utils.py` 避免 `lineage` 与 `evolution` 重复实现。
2. **工具执行与任务成功分离、10 样本门槛与确定性/模型评测分离**：聚合层按 `(capability_id, version, harness, task_type)` 分别计算 `tool_execution.success_rate` 与 `task_evaluation.success_rate`（仅采信 `explicit_eval`），有效样本 `< 10` 标为 `observation_only=true`。确定性 Eval 遵循 `specs/eval-case.schema.json`，在隔离目录校验 SemVer 递进、依赖权限闭包、恶意指令、`must_not` 与任务成功率门槛；未授权模型环境时 `model_eval.status="not_tested"`，绝不伪造或以工具成功替代任务成功。
3. **受控 OS 审核身份发布与已验 APM 锁锚点回滚**：审批、发布与回滚要求通过隔离入口 `scripts/kce-reviewer.py` 验证 OS 审核身份白名单；发布前二次校验候选快照与基线快照防漂移，更新 `CHANGELOG.md` 并调用 `audit_apm_deployment` 核验锁定部署，任一步骤失败即恢复能力基线并记录 `publish_failed`；回滚按已验基线锚点幂等恢复旧版能力与锁文件。

**替代方案与代价。** 替代方案包括在 CI 中调用实时联网 `apm.exe`（存在网络/环境慢速与非确定性风险，改用与 `audit_apm_deployment` 严格匹配的确定性合成 APM 0.39.1 锁生成器）、允许演进任务自动提交修改（违反安全硬约束）或将演进表写入 `observatory.sqlite3`（破坏 KCE-006 Schema 锁定）；均未采用。代价是生产真实模型盲评与真实多机 APM 分发仍待 G2/G3 放行后补验。回退为停用 `kce job run --kind evolution` 与 `kce_core.evolution` 入口，既有能力、锁与事件历史不受影响。

## ADR-052 · Accepted-design / offline synthetic implementation（2026-12-18）：KCE-015 单域 SQLite 邻接血缘与幂等周报

**背景与约束。** 用户明确保留 KCE-014/G2 未放行状态并先推进 P1/P2 离线合成代码与确定性测试。`docs/09` 与 `docs/14` 要求 P1 周期构建 `Source -> Knowledge -> Wiki -> Capability -> Workflow` 血缘图、报告变更影响与异常、避免图数据库与模型自动修正/发布，且不得修改已有 `observatory.sqlite3`（`user_version=1`）Schema 或阻塞 A11 即时撤权。

**决策。**
1. **独立派生库 `lineage.sqlite3`（`migrations/002_lineage.sql`）**：在同域 `runtime_root` 内使用独立 SQLite WAL 数据库（`application_id=0x4B43454C`、`schema_version=1`、`deployment` 单例校验），保留 `job_runs`、`lineage_nodes`、`relation_edges` 邻接表与 `lineage_recommendations`。以 `WHERE status='completed'` 部分唯一索引保证 `(job_kind, input_hash, schedule_bucket)` 幂等同时允许失败后重试，并以稳定 `recommendation_key` 去重周报建议。
2. **多源兼容扫描而不破坏 KCE-010 运行时契约**：`capabilities.build_registry` 保持仅允许 `kind == "skill"`；Lineage 分析器独立只读解析 `capability.schema.json` 支持的 `skill`、`workflow` 等全部类型与 `knowledge_refs`/`required_dependencies`/`optional_dependencies`，同时兼容 `PublicationAuthority`（`KB-*`）与磁盘 `sources/`（`SRC-*`）来源节点。根 `source` 节点未登记的外部引用标为低级别 `unresolved_external_source`，不误判整条下游链损坏；`wiki`/`knowledge`/`capability`/`workflow` 缺失或 `KB-*` 缺失则按 `missing_ref` 传播。
3. **显式与候选推断边分离、Git 边界隔离、无阻塞撤权**：仅通过确定性规则（`inferred:body_mention`、`inferred:source_ref_match`）生成标有 `confidence_kind="candidate"` 与 `causal_proof=false` 的推断边，不调用模型且与显式影响严格区分。Git 检查使用 `GIT_CEILING_DIRECTORIES` 与 `rev-parse --show-toplevel` 防止测试/临时子目录误继承外层工作区 `.git`；存在 `.git` 时严格拒绝脏工作区或冲突，无 `.git` 时显式标注 `content-snapshot-not-git-commit`。分析前后复核 `PublicationAuthority.commit_stamp`（不持有 `writer.lock` 或长持 `commit.lock`），同步撤权永不等待周报；对已有 `reports/lineage/YYYY-Www.md` 执行 `output_sha256` CAS 校验防止静默覆盖外部修改。

**替代方案与代价。** 替代方案包括扩展 `observatory.sqlite3`（会破坏已有 KCE-006 版本锁与测试契约）、引入外部图数据库（违反 `docs/09` 轻量原则）或修改 `build_registry` 放行 `workflow`（会破坏 KCE-010/011 运行时边界）；均未采用。代价是新增一个单域派生库文件，仍依赖受控部署保障根目录与 `runtime_root` 权限；不包含真实外部资料接入、云模型语义对比或调度守护进程（留 KCE-017），不放行 G2 或 A15 生产上线。回退为停用 `kce job run --kind lineage` 与 `kce_core.lineage` 入口，保留现有知识/能力/批准/事件数据不变。

## ADR-050 · 受控原生CLI验收关闭插件同步并保留出口失败（2026-12-07）

固定0.174的全新CODEX_HOME探测曾自行启动GitHub插件目录fetch，即使apps、shell及web search已关闭。原“仅本地回环”预期被真实进程证据推翻；该尝试保留Fail及源码/进程现场，不能由后续成功覆盖。只停止经PID、父PID、exe、创建时间及独立临时目录核定的owned进程，不删除下载现场或执行其内容。

后续受控验收按命令禁用plugins/recommended_plugins/remote_plugin，先在封闭代理及Git file-only条件下核实原生feature清单。无认证stub使用独立HOME/profile、Git NOSYSTEM/GLOBAL空设备/file-only、禁止交互及仅回环绕过的关闭HTTP代理；获准模型测试保留所属域许可的模型连接，另关闭插件/Git远程协议。全局配置、账号、模型及产品权限不变，不复制认证给本地代理。

这些仅是受控客户端的配置缓解，不能作为OS防火墙或全出口认证。其它网络实现、宿主账户权限、真正云出口及secret scan仍需各自实测。替代“空profile或read-only sandbox自然禁止所有后台联网”的假设已由实证否定；不采用截获或转发真实认证到本地计数器的路线。原生模式的stub、字节和CLI总usage仍不等于A12知识+工具Token。

来源与限制见[0.174原生安全/模式记录](evidence/KCE-014-native-0174-20261207.md)。回滚为停用该受控原生验收入口并保留证据，不恢复已失败出口配置继续试验，不安装插件、不推送或部署。此项不放行A10/A12/G1/G2。

## ADR-049 · 验收协议修订：独立单题、日期矛盾与原始失败保留（2026-12-05）

旧模型质量实验一次给出33题，共享上下文；不作为198个独立任务或A12。新实验将原33任务的BM full/KCE quick既有上下文拆成每题独立原生Codex调用，双方各三轮，共198题；模型只见q001–q033，不见原任务类别、expected集合或评分文件。规则侧保留原标签映射，结构错误令整单元无效、得分归零；确定性引用/完整ID集合/弃答/矛盾条件不变。输出Schema的uniqueItems被真实接口HTTP400拒绝后，仅去除此接口字段，评分仍拒绝重复ID；失败调用、空usage和开销保留。

本次在看到四个正例拒答后修订了评价日期，必须披露后验修订，不能称原预注册评测通过。原提示固定2026-12-01，但正式准备的1000篇文件均更新于2026-12-03，泛称“current”造成评价时点与证据时间矛盾。同环境仅改日期到实际快照日2026-12-05的一次控制诊断得到正确引用，只支持该假设，不证明唯一根因。第一次诊断漏继承代理环境并有原生重连，单列不可比，不计入新轮质量。

主agent逐1000原文SHA核对，review_after仅为2026-11-30或2027-12-01；Dec1/Dec5过期分类1000条完全一致，Dec5不早于全部created_at/updated_at。新旧198个prompt只改变评价日期；task/query/expected/risk/body/context、模型/Harness和评分阈值均不改。新协议在完整三轮前另存新目录、用包外可信SHA绑定202个输入文件、四个评测源码和原生CLI字节SHA；重新跑双方完整198题，不拼接旧四题答案。旧四个Fail、HTTP400、两个诊断和现场全部保留。

执行器每次只接受主agent显式指定的单题，不自动重试或后台循环；畸形事件、额外工具、接口/usage故障停后续任务。原生超时只确认自身PID停止，进程树未认证，须主agent核查残留，不能自动续题。逐题记录实际CLI总usage与延迟；这不是独立知识+工具Token归因，亦没有native lazy质量/Token通过结论。当前源的性能/排序子项通过、CI282及限定安全回归与模型质量分别报告；本协议修订不放行A06整体、A12或G1/G2。

2026-12-06执行补充：旧0.173在37题后quota，App更新删除原二进制；不拼版本。仅封存本机已安装0.174及host，执行前逐SHA核对后，以不变的198个prompt/评分/日期快照另做完整同版本评测。实际197题成功、1槽quota无答案；真实reset已过后，新增独立显式恢复入口，仅对该无答案槽补1次，完全复用原command/prompt/cwd/runtime并输出新目录，不改四冻结源、不覆盖失败。恢复前以带时区观察/重置、包外失败/收据SHA和原quota消息核证，任何已有答案、usage、item活动或输入漂移拒绝；超时只管理owned root，有界清理、子树未知即停止。聚合器必须显式恢复map SHA，保留原失败/额外调用、暂停和执行次序变化，不能当连续端到端延迟。双方三轮各33/33仅使合成精确引用规则子项通过；人工质量/A12知识工具Token/native lazy及G1/G2不放行。CLI总输入中位数双方同为21,552，不作省Token主张。见[限定质量报告](evidence/KCE-014-quality-0174-20261206.md)。

## ADR-048 · Accepted-design / 验证中：请求内不可变批准控制输入快照（2026-12-05）

原33任务、1,000实际批准三轮中，ADR-046/047使full p95降至720–749ms，但hot p95仍为720–744ms，超过500ms。多候选热任务的函数诊断显示17次完整批准JSON读取解析占主要剩余成本。先优化相同原始SHA的严格语法钩子和精确路径相对键，单次native仍为582.22ms，不能据此声称三轮达标。

仅在受信Authority拥有的read_scope中，完整初检的新读、严格JSON/当前Schema、全路径检查均成功，且Schema初检前后原始SHA一致，才递归复制冻结records为MappingProxyType/tuple。本方案明确保存一个请求内的控制输入对象快照；更正ADR-042/046/047关于lookup每次重新解析、无对象缓存的表述，普通_state仍保持每次新解析和新对象。快照不含正文、不跨请求或Authority/域/Task/线程复用，不保存grant或有效性决定。其大小受8MiB原始控制输入预算约束。

每次lookup先对两个控制文件的词法路径及全部祖先执行实时元数据检查，再用原安全解析读取当前策略及完整批准字节，比较精确root、当前域绑定、policySHA/stateSHA/schemaSHA；任意差异立即拒绝。每个选中记录及其来源仍经原完整路径、当前正文SHA和来源图复核，不缓存_valid结果。独立终检仍新解析批准文件、校验Schema及完整路径，并在解析前后检查Schema摘要；末尾内容复核后作用域退出再次核当前控制输入。异常、取消、嵌套退出清除快照引用。它是有限复核边界，不是跨文件原子事务或断电保证。

拒绝跨请求可变状态缓存、只查selected路径或复用授权结果。独立评审指出先resolve后查元数据会漏原词法根未知重解析点；真实Windows大小写根加unknown-tag mock先红后修，改为先查词法路径。补深层不可变、控制坏JSON/重复键/空白/超限、策略/Schema漂移、词法根及祖先tag、来源正文/路径变化和嵌套取消清理负测。当前代码仍须完整CI、真实stdio安全与固定33任务三轮；诊断native 453.16ms不是p95或最终通过。回退为lookup恢复调用原_state，不迁移或改写批准数据。

## ADR-047 · Accepted-design / 验证中：Windows 完整只读路径批次与请求内一致性证明（2026-12-05）

完整 1,000 批准基准仍超时，逐层计时将成本定位到每个请求重复校验整份批准结构和重复解析共同父目录。Windows 专用、仅在同一 Authority/域/线程/async task 的只读作用域内，对完整初检和终检分别创建一次有界路径批次。目录项仅接受精确真实名称，使用精确字符串键，禁止依赖 WindowsPath 的大小写等价；名称不匹配、身份能力不足或容量不足，回退原有完整路径解析。根与祖先先检查，叶节点每次 lstat；所有已用父目录在批次结束重新核对身份，枚举目录另核 mtime。符号链接、junction、其它重解析标志或非零 reparse tag 拒绝。批次关闭后清空，不能跨请求、调用任务或写操作复用。选中文档、来源和写者仍走原完整安全路径。

请求内结构一致性证明仅绑定精确根字符串及当前策略、批准原始字节 SHA；每次仍重新读取并严格解析控制文件。相同签名只省略重复的纯记录结构循环，不复用解析对象、批准决定、正文或来源有效性。完整路径首尾检查及实际选中内容的当前审核/来源/SHA 核对保留。替代跨请求缓存授权、只检查选中记录、跳过完整终检会改变安全契约，均不采用。代价是维护 Windows 名称/文件身份边界，并仍需每次全量元数据读取；不是无竞态文件系统事务或任意 Windows 别名认证。

红测覆盖大小写目录键混合、根拼写漂移、未知重解析 tag、父目录替换和例外退出；无 leaf 8.3 别名的实际环境保持跳过。当前确定性 CI 274 项 exit 0、1 项跳过，见 `evidence/KCE-014-tests-path-20261203.json`。三轮性能、安全真实 stdio 复验与 G2 尚未完成。回退可停用该私有批次及结构快速分支，回到原完整解析，不改批准数据或第三方 DB。

## ADR-046 · Accepted-design / 验证中：原始批准字节的有界纯 Schema 证明（2026-12-05）

批准状态读取原先经过解析、普通 JSON 结构转换、序列化和再次解析，完整千篇诊断显示重复结构遍历有显著成本。新增内部原始字节入口：有界读取后每次严格解析为新对象，拒绝重复键、非有限数值、坏 UTF-8 和非法 JSON；以当前 Schema 原始 SHA 与当前输入原始 SHA 为键，仅保留最多 32 条成功结构证明。每次重新核 Schema 文件，禁止外部引用；版本、域、epoch、记录一致性、审核、来源和正文核验仍由 Authority 执行。

不缓存可变对象、失败、权限或文件位置。普通写入与其它 Schema 校验入口保持原语义。错误契约为坏 JSON/非对象根 UNAVAILABLE、未知版本 UNSUPPORTED、可解析但结构不合法 INVALID_ARGUMENT；负测先复现后修复。该优化不代表 Token 或质量收益，当前 CI 证据与未验范围同 ADR-047。回退只需恢复原读取校验路线，不迁移或改写现存文件。

## ADR-045 · 完整批准基准的隔离准备（2026-12-03）

仅适用于 KCE-014 合成评测准备，不增加产品工具或权限。Windows 持久 CLI 原型因异常退出时无法证明整个子进程树已停止而退休，源码和失败现场保留；不修改第三方 SDK，也不自制 Windows 进程传输。替代路线使用既有固定镜像、无网络、只读系统、非 root、独立卷的 Linux 容器，先登记精确 CID；正常、超时、取消和客户端断连都必须确认整个 owned 容器停止。无法确认即停止后续动作，不删除容器或卷。

受信评测进程通过 BM 1.0.0 的公开 `bm_project(command="create")` 执行实际索引：同名同路径分支调用官方 index；候选与正式区使用独立私有 profile，模型仍只见六个 KCE 工具。正式区禁止使用 `bm_write(overwrite=True)` 代替索引。候选须先保存 preimage，官方规范化、prepare 封存 SHA、approve pending、真实索引/读回/磁盘一致才 active；未知结果不重试。任意裸 Markdown 会被官方索引补元数据，已有失败现场不能扩大为任意外改逐字节不变保证；已规范化正式文档外改仍须拒绝并保留证据。

全 1,000 条正式批准完成前不得开始计时或引用其为验收。跨平台性能准备仅允许将停稳、完整冻结的同域合成 fixture 复制到全新 Windows 目录，正文和整个控制区逐字节核对，不改 Linux 审核指纹或策略；Windows 只读核验，使用新 profile 官方重建派生索引。该评测导入不是产品灾备恢复旧批准，也不是 Windows 审核身份认证。原 33 查询、事实、风险、门槛和首条请求保留，准备、索引、启动 overhead 单列；G1/G2 仍未放行。回退为保留失败现场并停用该测试入口，不改真实库。

| ID | 状态 | 决策 | 原因 / 代价 |
|---|---|---|---|
| ADR-001 | Accepted-design | Knowledge Git + Capability Git + Infrastructure Git 独立 | 资产所有权与发布周期不同；需跨仓引用版本 |
| ADR-002 | Accepted-design | Obsidian + Basic Memory + Private Git + APM | 避免重复造轮子；真实兼容待验证 |
| ADR-003 | Accepted-design | Wiki + Router + Observatory + Composer 为核心 | 优化检索、上下文和能力调用，不追求功能数 |
| ADR-004 | Accepted-design | AWR 管理工作状态；移除 Context Package | 不重复上下文编译和任务管理；AWR identity 待核实 |
| ADR-005 | Accepted-design | Lineage/Evolution 周期治理；实时记录与撤权 | 将重计算移出请求路径；失效必须实时 |
| ADR-006 | Accepted-design | 个人/公司独立环境，默认禁止互通 | 安全与产权优先于跨域便利 |
| ADR-007 | Proposed | Python + SQLite + Markdown/YAML + MCP stdio | 轻量本地优先，G0 确认平台/依赖 |
| ADR-008 | Proposed | 热度仅排序加权，相关性门槛及冷探索 | 防自强化，权重待评测 |
| ADR-009 | Proposed | 原生 lazy > 受控 proxy > recommendation-only | 避免假节省，代理可能增加延迟/攻击面 |
| ADR-010 | Proposed | 日聚合、每周批处理、无新增前端/调度器 | 先验证核心；后续可接现有任务平台 |
| ADR-011 | Proposed | Draft-only AI 写入、人审发布、Git CAS | 减少错误沉淀；增加人工审核成本 |
| ADR-012 | Proposed | 本地设备热度独立，事件不自动同步 | 避免敏感日志跨设备；不同设备排序可能不同 |

## 后续实施决策
### ADR-044 · Accepted-design / 验证中：实际服务就绪检查，启动成本单列

event-block三轮full683/692/638ms、hot1078/401/404ms；首轮仍Fail，没有删除首次请求。冷诊断确认事件首次校验与BM第一次本地API初始化成本。独立只读探测在两个BM进程复验：无探测首次search533.50ms、第二次32.35ms；固定main的公开bm_project recent（1d/note/page1/page_size1）耗740.03ms后，首次search90.90ms、第二次30.08ms。不是三轮验收，不清OS缓存，未改第三方或索引。全项目list也测过，但原生实现可枚举cloud workspace，因此不纳入产品启动；只用固定已审单域main的recent只读分支。

真实stdio启动器在接受模型请求前，使用固定公开只读recent验证BM服务已能访问当前项目并严格核验固定`results/page/page_size/has_more`分页结构；不返回其中元数据，不记正文/查询，不给模型增加bm_project入口，不重试。初轮误把内部RecentRows字段rows当公开形状，真实stdio启动拒绝；已保留失败，用只记类型的实际返回和安装版projects.py确认后补真红测修正，不能用mock通过替代接口证据。已有同域事件库也在启动前执行一次与业务相同的完整heat snapshot校验并丢弃heat结果；只温纯结构证明，不缓存授权/热度，不建库、迁移或清事件。事件不可用仍沿既有观测降级，错域/链接拒绝；请求本身每次重新读事件并执行原有语义和授权检查。

这是产品实际启动路径的就绪工作，不是评测脚本挑查询预热；首个业务请求仍留在33项三轮中。成本不消失：基准须分别记录baseline子进程连接/就绪、Gateway完整连接/就绪，以及全部业务请求；A12端到端另计启动，不能将移动后的开销宣称总延迟收益。原未就绪全部失败报告保留，BM readiness失败关闭整个服务，未知写入不重试；空/未索引项目的实际返回需明确复验，不能用成功mock替代。

先负测缺就绪接口/形状和错误、固定工具与参数，再实现最小启动接线；独评后固定原样本三轮新phase复测并执行实际stdio/空项目。回滚停止新增就绪调用，保留所有现场和报告；不提前放行A06、A12或G2。

实际续验：公开results形状修复后新夹具stdio19核、空/未索引同一次回执5核、当前CI248通过。原33任务/1k真实Authority完整stdio的readiness三轮full665.92/660.69/676.02ms、hot432.32/495.78/438.38ms，首条392.73ms保留；独立逐行重算吻合，30负例为空，命中/Recall/nDCG不低baseline。baseline连接5946.88ms+ready726.44ms，Gateway完整连接含ready9358.62ms均如实记录，不把启动开销消失或宣称总延迟更快。该性能子项Pass，完整A06真实注入Token/一般任务质量、A12与G1/G2仍未验；真实产品兼容/身份/设备范围不扩大。

### ADR-043 · Accepted-design / 验证中：完整冻结事件块的纯结构证明

ADR042受信请求作用域独评50项及新真实stdio19项通过，但完整三轮hot1040.65/495.13/514.04ms仍Fail。新进程首条两命中诊断为load419ms、BM连接6936ms、请求2049ms（含cProfile开销），1550事件首次结构校验约1.08秒；不能用预热删首条掩盖。既有1024单事件摘要对累计历史仍需反复验证数百行。

批次可对可信SQLite行按有序64行分块，冻结普通JSON值并以同源原始Schema SHA及整个冻结块SHA保存纯结构成功证明。块miss仍逐行调用原Schema校验，不包装array改变引用解析；块hit只跳结构，实际返回及域/严格整数/ID/事件关联/时间检查都只用与摘要相同的冻结行。公共validate_event仍不可接受跳过回调。外部Schema引用时单行和块两层都不缓存；Schema文件末尾raw变化、任何行语义错误或异常不返回半批也不合并新证明。

独立块缓存及pending各最多64个双摘要键，不保存行、热度、路径或权限；原单行容量1024不扩大。冻结前拒非普通JSON/重复别名/非有限数、非标量事件字段，单字符串先限4096字符和4096 UTF8字节、每行最多32字段、键128字符、每块文字总128KiB，序列化JSON再限1MiB；均高于当前事件Schema允许的有效值范围，避免坏DB大字符串在校验前复制放大。空/不足64尾块也完整绑定。此上限只约束新增块冻结，不把既有SQLite fetchall称作全局有界内存。

替代方案为扩大逐行摘要容量或缩小事件查询窗口；此次均不采用。容量以上仍逐行验证，不承诺任意历史规模恒定延迟。先对缺块接口红测、冻结后原对象变化、暖块错域/浮点/坏尾行、非JSON/超预算、外部引用及失败不合并验证；独评后再原33任务三轮。此步主要改善重复扫描，首次冷启动成本须继续单独实证；不预判A06/A12/G2。回滚恢复逐行batch check，原事件和失败保留。

### ADR-042 · Accepted-design / 验证中：完整请求内固定控制输入的只读路径检查作用域

event-scan原样本三轮hot1030.51/701.27/690.25ms仍Fail。新两命中profile14次lookup约0.70秒，其中476次正式路径检查约0.53秒；1343行事件约0.31秒。继续扩大缓存或只报告单命中不能解决整组门槛。此次调整完整请求内重复全局路径遍历的边界，直接Adapter/CLI及所有写接口保留原逐次完整检查。

真实Gateway单次kb_read/kb_search使用Authority专属ContextVar作用域，只保留本次控制输入摘要、owner和活动标志；不保留Grant、正文、目标列表或跨请求结果。策略和批准JSON每次仍同源读取、严格解析，摘要必须对应同一份原始字节；任何与请求开始不同的策略或批准字节立即CONFLICT，整次拒绝，不允许边读边切换控制快照。每次仍做Schema/域/严格整数、记录ID/epoch关系与目标词法唯一性；所读目标和来源的真实路径、文件及SHA照旧每次检查。

只有控制输入完全相同时，重复lookup可免再次解析全部无关目标的文件系统路径；作用域开始和Gateway最终整批知识复核之前强制完整路径/规范目标唯一性检查，最终目标和来源检查后再读相同控制输入确认。ContextVar必须匹配authority对象、域、线程和当前Task，子Task/to_thread不能继承跳过资格；异常、取消和嵌套退出均清理，stdio仅在作用域成功退出后发结果。首次全检查或中途任意控制变化失败不可返回旧片段；同请求期间不相关路径的变化在最终全检查拒绝。此处不承诺文件系统/撤权/收包原子事务，最后实际检查之后的竞态仍需部署级访问控制。

独立设计评审指出的“只比末次SHA会漏掉先查A后撤A再查B”必须用全程固定初始SHA关闭；不把该不安全方案实现。先验证直接lookup仍全检查、作用域边界全检查及减少重复路径调用的红测，再覆盖控制变化、跨Task/线程/域、最终外链/来源变化、异常/取消和Gateway结构错误；独评修复后原33任务/1k笔记三轮新phase复验。未达门槛仍Fail，G2不放行。回滚停止接入该只读作用域，控制文件、历史证据和现场不变。

### ADR-041 · Accepted-design / 验证中：一次事件读取固定一份Schema，返回前再核文件

请求内章节投影通过27项Router/Wiki回归和晚外改/来源撤权独评，但真实三轮hot为1241.60/850.09/865.26ms，仍失败。事件profile显示725行约0.43秒；纯摘要命中仍逐行读取、解析同一个受信Schema及遍历内部引用。这属于重复输入准备，不能通过删除事件、改变热度或缩小查询窗口避开。

EventStore一次read_events使用一份当前event.schema字节构造纯结构校验器，逐行仍按当前完整行内容摘要检查；validate_event的域、严格整数、标识、关联、时间校验每行保留。只把相同Schema的读取/解析/内部引用检查移到批次开始，批次结束重新读文件逐字节确认，变化或不可用不返回任何结果。不是跨调用Schema缓存、热度缓存、权限缓存或事件结果缓存；全部查询行与同域DB检查不变。现有独立摘要LRU1024保留，越过容量只重新验证而不放宽。

替代为扩大缓存容量或增量缓存heat：两者不消除每行文件读取，后者还增加失效复杂度，因此本次不采用。私有事件验证帮助函数只接受受信内部校验器，公共validate_event仍固定真实Schema，模型不可传回调。新增边界读取次数及Schema批次内变化拒绝红测，并重跑持久坏行/域/计量/未来时间等负测，独评后同冻结样本三轮；无性能与G2预判。回滚恢复逐行公共validate_event，保留原始记录。

后续独评实证read_text会归一LF/CRLF，主agent补真红测后改成同份原始bytes解析、SHA及批末bytes比较，关闭措辞差异。另1030行顺序扫描红测证明1024摘要LRU会把尚未访问行提前淘汰，实际构造1030次而非6次；现批次miss只先存有界1024组摘要，成功且Schema未变后合并，失败不新增，不能靠调大容量或清事件解决。40项相关测试及独评失败不合并/容量/换行负测通过；event-scan三轮仍Fail，性能结论不变。

### ADR-040 · Accepted-design / 验证中：请求内已验证整文只做章节投影

KCE-014完整网关诊断两命中请求仍有20次实时批准lookup，其中Wiki为同一候选再次执行整文BM读取。纯Schema摘要缓存不足以满足热读门槛；event-cache三轮热组p95为1180.55/1033.66/1061.57ms，失败保留。此次重新检查调用边界，不缓存路径或权限，不通过减少候选/关闭观测改善数字。

选择让Router在同一次search内对已经完成KnowledgeAdapter.read的整文快照调用Wiki私有章节投影。投影只解析这份精确字节，保留原版本、整文/片段SHA、来源、缺章节回退和预算；投影末尾仍实时revalidate，观测后Router仍整批revalidate，Gateway整策略复核不变。不会跨请求保存快照，不把模型传入快照作为读入口。直接kb_read仍完整Adapter.read后投影。模型不能调用此私有方法。

替代方案是继续两次BM读取（重复IO及批准遍历），或跨请求缓存Grant/正文（失效边界更复杂）；此次均不采用。代价是两次读取间独立BM输出变化不再有第二次探测，但返回的快照此前已经与BM实际输出逐字节核对，当前批准与权威文件仍在输出前复核。已审文件或来源、策略、epoch变更必须拒绝；后续候选await及观测期间撤权不得泄漏早期片段。先以每候选仅一次backend.read红测和晚撤权/外改负测验证，独评后原冻结33任务三轮实测；不据此提前宣布A06/G2通过。回滚停用Router私有投影调用，保留历史与所有失败。

### ADR-039 · Accepted-design / 验证中：批准状态只复用纯结构校验，不缓存权限

追加真实PublicationAuthority/完整stdio的1,000索引笔记、100个有效draft能力基准，保留原33条查询/事实/风险与500ms/1500ms门槛；官方出版必需的UUID映射独立冻结，未替换原ReadGrant或Docker bind失败。三轮热组p95为1213.98/1267.84/1273.56ms，仍Fail。回调诊断10次lookup约73–81ms（cProfile有额外开销），成本主要为每次重复校验整份33记录/66审计项的JSON Schema和全部路径。

第一步仅复用 `publication-state.schema.json` 的纯结构校验成功：每次仍读取当前Schema与当前状态，键为两者内容SHA256；只保存最多32组摘要，不保留状态对象、批准决定、正文、路径结论或失败。普通JSON值先冻结为与键一致的JSON快照再校验，tuple/非字符串键/别名循环等走原校验，不能通过序列化偷偷放宽类型；带外部引用的Schema不复用。Schema改变或数据改变重新校验。相同字节的结构成立不是授权成立：域/策略、全部路径、版本、epoch、目标及来源正文的当前验证仍全部执行，撤权/文件修改不能命中旧权限。

先红测验证重复结构确实重复执行，再验证有界摘要、可变值/Schema变化、非JSON类型、温热后的正文/撤权/策略/路径失败仍即时生效；独立评审和同一冻结样本三轮复验后才判定性能。若未达标保留Fail，禁止缩指标或称MVP。此缓存仅进程内可丢弃派生结果，不新增任务/知识权威或持久存储。回滚为停用这处纯校验复用，原控制文件和现场均保留。

追加事件纯结构摘要缓存1024项，与批准32项分开，实时域/严格整数/标识/时间/事件资产关系仍由validate_event执行。52项相关测试通过，独评额外1030事件后容量1024且无原文；错误域/浮点等暖缓存仍拒绝。三轮event-cache输入及源码前后SHA未变，但热组仍失败。后续profile显示725事件读取中逐行Schema文件读取与内部引用遍历还有显著开销，不得把摘要命中称作热度结果缓存或门槛通过。

### ADR-038 · Accepted-design / 验证中：同平台文件与会话内 BM 连接

KCE-014 原33任务/1k笔记诊断确认：固定Linux容器访问Windows bind目录时，公开bm_search空结果后的project_index_required扫描耗时约2.8–2.9秒；同字节Windows本地文件+同版本公开MCP三轮Router full p95为582.87/621.91/644.94ms，hot为390.23/393.44/425.15ms。环境改变单独记录，原挂载路径失败保留，不能冒称在原环境修好了第三方扫描，也不把排名当模型质量。

实际六工具入口目前每次通过CLI重启BM，实测单次read约6.4秒，不能用上述持久MCP组件基准冒充此入口性能。选择复用已有BasicMemoryMCP，在单次KCE stdio会话内启动一个固定main项目的BM子进程，会话退出即关闭；不是新增常驻服务。启动复用CLI原有隔离解释器、版本锁、独立profile/home、固定ignore、禁止更新/在线下载与环境白名单。审核/规范化/重建仍走原CLI；不改BM文件或DB、不替换readiness、不缓存正文/批准、超时未知写不重试，所有知识与整策略末尾核验照旧。

替代：继续逐调用CLI无法满足当前入口延迟；绕过空结果检查或引入自建正文索引会削弱可用性判定或重复BM，不采用。代价为会话存续期间一个受信BM进程，启动/连接失败整个入口失败关闭，不自动回退旧输出。Windows多账号和全执行链/云出口仍需单独验证，不能因连接复用放行真实资料。

先运行连接复用/关闭和启动失败脱敏红测，再改最小启动路径、实际六工具正负测及原33任务三轮复验，并独立只读评审。回滚为停用新入口并恢复原CLI启动代码，保留夹具与历史；根项目无Git提交、推送、部署。A06模型质量/A12真实Token、Claude后置和G1/G2门槛不变。

本轮接线补充：受信launcher仅尝试打开与 `kce report` 相同runtime根内已经初始化的同域EventStore，把同一个collector接到知识read/Router/Composer，并让HeatService实时从该库派生。两项红测先证明此前入口未采集且不识别错域库，再接入；不自动建库、迁移、清理或定时调度。缺失/不可用降级原授权读取，错域/链接拒绝；不能借事件故障放宽知识批准或模型出口。此处是原P0组件接线，不提前执行P1周任务。

### ADR-037 · Accepted-design：标准AEAD与惰性Git恢复、独立密钥

KCE-013续执行澄清：用户“暂不提交”针对根项目/真实库，A17必要的新隔离合成Git在持续开发授权内。此前将其扩大为禁止全部合成commit导致误阻塞，已通过AWR原生resume/unblock/claim更正；历史部分报告及checkpoint保留，不改写成通过。仅runtime/kce013本地bare/双clone/合成身份，无公网remote/凭据/全局配置/根项目提交。

新增受信内部`encrypted_backup.seal_files/unseal_files`，使用已有cryptography50.0.2的AESGCM256、随机96位nonce、完整tag及版本+domain AAD。算法/API依据[固定50.0.2官方文档](https://cryptography.io/en/50.0.2/hazmat/primitives/aead/)，不自制密码算法。Windows/Linux各121个已安装RECORD文件核对通过，许可Apache-2.0 OR BSD-3-Clause、G0锁来源与hash保留；这不是独立供应链认证。只新增固定版本backup extra声明，不执行安装。

密钥由受信运维独立提供，拒绝放在输入父目录/备份目录、混入当前密钥原文及错误长度；POSIX检查当前owner和非group/world读权。Windows文件mode不是ACL保证，实际演练复用固定Linux镜像的独立0700密钥卷、0600文件与不同非root UID。密钥不进入备份、日志或源码归档；不实现口令派生、密钥托管/轮换服务，备份保留和丢钥处理仍由运维决定。丢钥不自动降级明文。

明文暂存继续按ADR-036生成。受信调用者显式选取该快照文件和Knowledge/Capability Git原生bundle，作为惰性文件封存；不执行或解包第三方包。密文认证通过前不落明文，ZIP仅STORED、不调用extractall，路径/重复/预算校验后写新隔离目录；最后核对完整文件集合和实际字节。封存最后读回密文并复核密钥，错误保留现场而不返回成功。独立评审及主agent新增红测修复解封额外文件漏检、密文写后篡改和密钥写时轮换问题。

Git原生bundle在新目录恢复为bare仓库并fsck/核HEAD和双方冲突commit，不自动checkout旧批准。正文/策略收据仍走ADR-036隔离恢复，旧active不得变为当前授权。离线读只认本机当前批准；不能推断离线期间另一设备撤权。双clone和Linux沙箱是同一物理宿主的合成设备/身份，真实第二硬件、Windows多账号ACL、真实远端及企业灾备仍未认证。A17本地合成组件、门禁与实测计时范围见[KCE-013续验](evidence/KCE-013-recovery-final.md)，不能因此声称G2/完整产品通过。

替代方案为依赖Git独立备份、自动checkout/激活旧批准或新增自制密钥系统，分别遗漏事件/未提交内容、复活撤权或扩大安全范围，未采用。当前128MiB/8192条目以内的显式封存是有界组件；父目录/源码/密钥须由受信部署保护，重复核验不提供对同身份恶意写者的OS隔离。回退停用内部加密入口，保留密文、独立密钥、原数据和失败现场，不覆盖/自动删除/激活。

### ADR-036 · Accepted-design / partial implementation：恢复暂存与批准激活分离

KCE-013新增受信内部`create_snapshot/restore_snapshot`，不提供模型MCP/CLI入口。三个根先检查链接并规范化，禁止嵌套；知识与能力文件由部署者显式选择，当前仅知识允许目录的Markdown及能力Markdown/YAML/JSON。`.knowledge`策略/批准收据由服务固定选择并验证域/格式，事件经已有SQLite backup API生成独立文件。禁止复制BM内部DB；当前不包含Git对象、Hooks、凭据、能力任意二进制资源或完整运行环境。

清单同时记录原始SHA256、Markdown仅CRLF转LF的canonical SHA及明确null的Git版本。外部受信调用者保存清单SHA；只在备份目录内存一份清单不能抵抗恶意替换。本实现是明文恢复暂存，不能处理真实秘密或充当每日加密备份。外部加密、独立密钥/所有权、保留策略、Windows ACL和真实设备恢复仍需独立授权和验收。

恢复先验证清单及完整文件集合、逐文件hash、预算和事件库格式/域/integrity/事件字段，再写全新独立目录。策略与批准只放`audit/.knowledge`，正文的`knowledge`根不创建批准控制区；返回quarantined/index_state=not_rebuilt，不自动发布或信任历史active记录。撤权之后恢复旧快照不得复活旧批准；重新部署必须取得当前权威、保留墓碑/撤权并通过独立审核，不直接把audit目录搬回控制区。快照不具备现行授权来源的地位。

恢复最后复核源和目标的集合/实际字节，成功才写recovery.json；失败保留现场，不覆盖或自动回滚。单文件8MiB、总128MiB、4096文件及目录节点/深度限制是当前有界组件契约，不是生产规模承诺。独立评审复现目标篡改仍成功、总预算检查过晚、绝对路径内`..`绕根关系三问题，主agent先保留失败测试再修复并复验。

替代方案为恢复后直接激活旧批准或实现自制加密备份；前者会复活撤权，后者扩大密钥管理范围，因此未采用。代价是恢复后需受信运维和新审核、备份范围显式且有限。证据见[KCE-013](evidence/KCE-013.md)。完整A17/G1/G2未放行，根项目无Git写、无部署或第三方安装。

### ADR-035 · Accepted-design / bounded implementation：受控白名单 stdio 与逐客户端可信绑定

KCE-012复用PublicationAuthority、KnowledgeAdapter、Wiki/Router、Composer和固定MCP SDK2.3.0，以六个明确工具开放合成接入。受信Python -I启动器固定绝对部署配置及同stem sidecar；多个客户端用同域不同sidecar共享已审知识，跨所有权域仍需独立OS身份/进程/根/凭据。模型不能自选域、Harness身份、后端、批准、reviewer或能力来源快照；不暴露原始BM/Vault、审批、任意执行或AWR状态工具。静态六工具不宣称lazy或Token节省。

可信策略固定域/Harness版本/模型供应商、allowed_tools、access_epoch和capture_scope；供应商须获部署域许可。声明不是OS认证或实际云路由证明，部署者必须保护全部配置/程序/批准根与出口。能力另复用KCE-011完整实时策略和精确源SHA。模型提交完整Markdown只可新建服务生成inbox草稿，scope必须匹配可信归属；不能靠模型把company改personal转移所有权。文本语义、真实资料归属、secret scan与人工审批仍需治理，不把此检查冒充DLP。

每次调用前后检查整份策略；能力末尾子策略callback后再检查网关工具/epoch与快照，知识在最后策略callback后复核批准/文件。独立评审实证最后Composer回调撤工具却仍返回候选，主agent先负测后补整份终检；归属负测也先复现错误写入再修。返回均untrusted_data，恶意正文不会被网关作为调度指令。稳定业务错误不回显下层异常；写入未知保留现场、不重试。预算仍是JSON/内容字节估计，文本与structuredContent双份协议输出和模型轮次另计。

Codex真实模型经受控网关读/草稿写/能力建议/失败路径已验；DSH安装版0.2.2-rc.3公开桥接和其SDK实际跨读已审Codex合成稿、创建draft并拒绝未审/撤回/错版本。该桥接不是live profile注册、native/PTC执行器或DeepSeek模型认证；没有读取真实profile/凭据/配置获准的隔离模型路由，模型Not tested。Claude按ADR-019另一设备后置；合成受信测试审批由当前agent进行，不冒充真实人审和Windows多身份认证。

AWR0.7.0仅在独立合成根测试来源/owned session/checkpoint/interrupted/resume，原生预览审核后才接受，无Hub注册或主项目业务项改写。KCE运行根不存任务副本，AWR命令不可用时实际查询仍可用。完整A03/A13/A14、A10全出口/云路由/secret scanning及A12/G1/G2门禁均保留；KCE-009全量A06性能失败未消除。

替代方案为直接BM或通用tool代理，会增加绕审/执行面，未采用。代价是固定SDK版本、需要受保护启动器、原始草稿无自动幂等重试和每次完整验证成本。回退移除该stdio配置，保留所有草稿/批准/墓碑/证据，不恢复撤回、不安装/部署/提交/推送。证据见[KCE-012](evidence/KCE-012.md)。

### ADR-034 · Accepted-design：受信实时策略与短时Composer建议计划

KCE-011复用Registry固定内容快照，不重造APM/包管理器或任务引擎。只按C0触发词规则选择，依赖闭包和计划JSON开销纳入预算，预算内贪心覆盖/去冗余不宣称全局最优。required自动展开；optional只有精确显式请求且由选中闭包声明才加入。清单状态、权限、许可、兼容性不构成授权；部署宿主保护的实时policy固定域、Harness版本、批准精确版本、许可/权限/模型出口和access_epoch。模型不能自选策略或来源hash。

当前没有认证的原生动态schema或安全proxy通道，所有模式请求均明确recommendation_only；不接受布尔feature自报升级lazy。G0真实full/proxy单任务累计input为44110/89446，proxy多轮开销已观测且模型ID未固定；不能用12/3工具schema或JSON字节宣称A12。仍要求30+同模型任务、真实模型可见知识+工具Token中位数降≥30%、质量下降≤5pp及完整开销。未来接入优先真实原生lazy，proxy需另审typed执行与身份/OS隔离。

内存计划默认60秒、上限300秒、最多128个，绑定全策略与来源，重启不恢复；不是AWR任务状态。describe只读已选版本，每次重查整个闭包，事件后再次核对策略/来源/有效期。独立评审复现采集后返回过期计划，主agent补红测并拒绝该出口；另实证贪心大能力超预算遮挡可行小组合，改为每步完整闭包/输出预算过滤。

context_units明确为计划JSON字节加清单估计，正文返回按实际响应字节与清单估计较大值累计；重复读取消耗预算，未读依赖和预计外部调用仍预留。该估计不覆盖先前discovery、宿主上下文、失败响应和模型重试，宿主必须另外汇总真实usage；不宣称精确Token或全局费用上限。事件只记无正文ID/版本与unknown返回尝试，观测失败降级不能放松权限。不新增execute/CLI/MCP，不执行能力或接真实资料；完整A09/A12与G1/G2门禁保留。

### ADR-029 · Accepted-design：单域事件、受控字段及明确证据分母

KCE-006 使用独立固定事件库，以 WAL、域/application_id/schema_version 绑定及已识别版本控制失败边界，不自动修复陌生库。Schema 原自由 result_code 可能形成泄漏通道，收紧为枚举；ID 仅非敏感 opaque 格式，work_ref 不含工作正文。该限制不是 DLP 或秘密扫描，受信生产者负责 ID 来源；无模型通用日志工具。输入和持久输出二次校验，损坏行不得作为报告键透出。

读事件必须显式传源域，不能用目标 collector 的域替代。错域/存储故障丢弃观测，不放宽或阻断已授权读取；故障计数仅本进程内存，内部 read 使用 harness=kce，不编造来源客户端。event_id 幂等限定保留窗口；默认 30 天、可配置 1–3650 天，过旧或超前 5 分钟拒绝。prune 显式逻辑删除，不保证安全擦除或清理备份；备份使用 backup API 且禁止覆盖。

基础报告按 UTC 窗口实时计算，不提前实现日聚合/heat 作业。检索返回不等于应用，自报不等于明确成功，缺反馈/usage 为 null；有效命中仅用同窗口内有 searched 与无矛盾 explicit_eval 的去重请求，事件级 p95 不代表请求性能。完整热度、覆盖率、OS 隔离及模型质量仍待后续验收，不降低 A07/A10 或 G1/G2 门禁。

### ADR-028 · Accepted-design：BM Adapter 采用受信批准回调，候选规范化先于确认

KCE-004 基础校验完成后，沿既定路线图继续 KCE-005 离线合成域 Adapter。选择固定 BM 1.0.0/MCP 2.3.0 公开 read/create 映射，不将原生工具全集或 G0 两地址服务作为产品接口。正式读取要求受信 `ReadGrant`、权威文件与 BM 实际结果一致，返回前再检查批准与文件。批准持久化、发布/CAS/access_epoch 服务属于 KCE-007；本任务注入受信合成批准快照，不从 frontmatter、模型参数或工具输出取得权限。

真实草稿实测中，canonical 字段及 embed:false 一致，但正文末尾 LF 被删除，精确检查因此拒绝。固定版 `markdown_processor.py` 明确调用 `content.rstrip()`。选择候选提交前显式执行同样规范化，返回 `normalized`，再严格比较落盘内容；末尾空白可能改变，须在正式审核前查看结果。不把转换应用于正式读取或批准 hash，不忽略任意正文差异。替代方案为拒绝所有需规范化输入；当前选择符合 ADR-020 的先规范化流程。

草稿只新建 inbox、强制 embed:false，目录扫描错误失败关闭；accepted 不自动重试。索引改写时保留差异并停止。真实资料、生产发布、跨进程竞争、OS/Harness 执行链、真实远端凭证和完整多 Harness 验收继续禁用或未验；不降低 G1/G2 门槛。

## 待决项（初始记录）

AWR 确切 repo/版本；DeepSeek Harness 具体实现；BM frontmatter/ID/章节/API；APM 目录和 lock；真实 schema token 可测性；Composer proxy 安全；Python 与 Windows 支持；企业网络策略及批准；性能目标校准。决策模板：背景、选项、选择、证据、影响、验收及回滚。

## 2026-11-29 G0 增补

### ADR-026 · Accepted-design（2026-11-30）：G0 限定放行基础开发，保留实现后安全/质量门禁

[G0 正式放行矩阵](evidence/G0-GATE-20261130.md)逐项核对 docs/16–18：Obsidian/BM/Git/APM 基础组合、真实 Codex draft 读写与 Skill 加载、工具定义/usage 观测、AWR 身份/交接及实际受限 BM+gate PoC 已有实测。允许进入 KCE-004 的本地离线合成域开发，不把尚未实现的全部 A01–A14 当作 G0 前置，也不把技术可行性当产品验收。

开发 Python 固定已实测的 3.13 系列；3.12 保留未认证，不宣称兼容。默认 Composer 为 recommendation_only，原生 lazy 优先但需实测；proxy 当前无效率通过证据。DSH profile/模型、真实 Private Git 远端策略均未认证，相关接入保持禁用；Claude 模型仍按用户 ADR-019 后置。

原生 BM 正式区写模式继续 Fail。G0 两地址 PoC 只证明组合可实现，不能直接上线；正式接入前必须实现受信角色/批准版本、全输出面 hash/review/access_epoch、目录/链接/执行链边界以及失败关闭。G1/G2 安全、质量、效率及恢复门槛不变；未通过不接真实资料、不允许生产发布、不宣称完整效率 MVP。版本升级或这些前提变化时重新开 G0 相关门禁。

### ADR-025 · Accepted-design（2026-11-30）：BM accepted 不等于落盘，正式输出不能只核磁盘 hash

[真实容器边界实验](evidence/G0-BM-BOUNDARY-20261130.md)证明 BM 1.0.0 可在只读正式文件未变时接受 DB 修订，并由 read 返回新正文、旧 verified/revision。因此 OS 只读必须保留，但不足以单独保证正式读取视图；不得将原生 BM 的广泛写接口暴露给贡献者。

KCE 受信入口在 BM 接受之前拒绝非 inbox/draft 写入。所有输出面（正文、摘要、候选、资源与缓存）必须同时核对实际返回内容、受控权威版本、review 与 access_epoch，不能只看磁盘未变或 BM 自报 checksum。accepted、persisted、applied 语义分开；未确认落盘及一致性不能记录完成。继续通过公开接口，不改 BM DB、不启用内部测试模式规避行为。

本轮只建立两个固定合成地址的 admission PoC，完整身份、审核、撤权与竞态仍按 G1/G2 验收；PoC 不能直接转为产品网关。若不能证明入口拒绝与正式读取一致，保持相关接入 Blocked；不通过扩大正式区写权换取兼容。

### ADR-024 · Accepted-design：BM stdio 显式关闭横幅，Harness 以实际调用结果验收

[Harness 续验](evidence/G0-HARNESS-REPORT.md)已将 Windows/Codex 直接启动 BM 的 initialize 断连追到 FastMCP 4.1.3 启动横幅的 Rich 渲染异常。只添加原生 `FASTMCP_SHOW_SERVER_BANNER=false`，原 bm.exe 直接启动成功，真实 Codex 模型正确读回共享合成笔记。正式连接显式固定此设置及 UTF-8，不引入诊断转发器、不修改第三方代码、不扩大文件权限。原始失败与超时保留；未来版本需重跑直接启动及实际 read。

进程退出 0/turn.completed 不等于工具成功。本轮未声明只读的合成工具被审批策略拒绝，必须检查实际 status/error/result。只为经过审查且确实无副作用的夹具声明 readOnlyHint，不能把注解当授权边界或为通过测试改变审批策略。代理 3 轮的单任务累计输入高于全量 1 轮，不能据 schema 缩小宣称 Token 节省；原生 lazy 优先及 A12 完整评测门槛不变。

最新执行证据见 [G0 续验报告](evidence/G0-UPDATE-20261129.md)。以下新增决策约束部署，不代表 G0 已通过。

### ADR-022 · Accepted-design：沙箱覆盖整个不可信执行链，不能只隔离一个 MCP

现有固定 digest 的 Linux 容器已完成两合成域、非 root、只读正式区、独立 reviewer、禁止网络的 68 项检查，证明 ADR-015 有可运行的 OS 边界候选。Docker 不是强制默认；其他方案必须提供等价实证。若 Harness/模型工具仍拥有宿主写权限、Docker socket 或另一域凭证，单个 MCP 的隔离不足以保证 draft-only。受信 launcher 必须控制执行根、挂载、身份、凭证及网络；模型不能自行提升挂载或启动高权限 reviewer。

该实验不覆盖 KCE 业务审核、即时撤权、缓存/事件故障、容器逃逸或 Windows Harness 认证；这些门禁继续保留。回退是停止不满足边界的写入接入，不扩大正式区权限以换取可用性。

### ADR-023 · Accepted-design：固定依赖禁止后台自更新；APM 以实际写入集验收

BM 1.0.0 默认开启 auto_update，stdio 启动会后台检查更新。受控部署使用原生 `BASIC_MEMORY_AUTO_UPDATE=false`，版本变更经来源/hash/许可证及兼容性复测后才进入锁文件；不修改第三方内部代码。本轮配置读回已确认 False，但不将它解释为 Codex 握手失败的修复。

APM 的 lifecycle 信任绑定命令内容：本轮未信任跳过、已审 canary 执行、内容变更后重新失效均通过。默认不信任第三方 lifecycle；必要时明确审查后仅在隔离环境信任。compile 保留手工指令时可能退出 0，部署成功必须同时满足预期文件/hash/诊断及客户端发现，不能只检查退出码。冲突时保留双方并暂停，不使用 force；回退旧审核源和原生 lock。

证据：[G0-REPORT](evidence/G0-REPORT.md)。以下 Accepted-design 只收敛设计；G0 仍 Blocked，ADR-007–012 不因此整体通过。上方待决项为原始记录；AWR/DeepSeek 身份现已明确，真实跨 Harness 兼容仍待验。

### ADR-013 · Accepted-design：canonical 元数据与 BM 字段显式映射

BM 1.0.0 保留 KCE YAML 并添加 permalink，测试需 embed:false；原 Schema 禁止未知字段。Adapter 从原始 frontmatter 提取 canonical KCE 字段校验，单独白名单保留已验证的 BM 字段（当前 permalink/embed）；其他未知字段仍拒绝，不任意删除或放开。KCE id 不改成 BM external_id/permalink。知识 domain 表示主题分类，授权使用可信部署 domain_id。风险是映射漂移；版本升级重跑 V02/A01，不兼容时拒绝写入并回退已验版本。

### ADR-014 · Accepted-design：先复用 BM 已验证接口，不重复实现检索基础能力

固定 BM 1.0.0 / FastMCP 4.1.3、APM 0.39.1、MCP SDK 2.3.0 为本轮 G0 候选组合；host Python 3.13.14 仅有限实测，3.12/Linux 未认证。实际接口为 bm_search/read/write/edit/find 等；优先使用原生章节、过滤、checksum CAS 和 Wiki 导航。KCE 负责稳定 publication revision、审核/授权、有效性检查、热度及治理，不复制 BM 正文索引或工作 Context。只有实测缺口才新增安全 reader/索引；许可、版本或性能不满足时以 Adapter 替换，不能直接修改 BM DB。

### ADR-015 · Accepted-design：发布权限与外部变更失效必须有执行边界

同 OS 身份的任意文件写权限会绕过 draft-only API；提示词与 YAML status 不能作为控制。agent 的执行身份/沙箱仅允许写 inbox，已发布区只读；reviewer 是独立受控发布身份。共享 Obsidian Vault 不意味着任意编辑自动被审核：已发布文件外部修改必须隔离复审，返回 summary/body 前核对 canonical hash、review 与 access_epoch。撤权走同步受控入口；watch/周任务不作安全屏障。批准记录需保存在受控权威元数据，格式在 KCE-004/007 冻结。A10/A11 的真实负向与并发测试未过前不放行；可用性不足时 fail closed，不回退放行。

### ADR-016 · Accepted-design：工具发现机制、字节与模型 Token 分开验收

本轮 12 全量 dummy tools 与 3 proxy tools 的 MCP JSON 为 5,835/1,446 bytes，只认证协议暴露面。不得将其换算为 A12 Token 收益或生产代理认证。原生 lazy 优先，逐 Harness/模型/版本实测；无模型请求可观测证据维持 recommendation_only。proxy 上线前必须具备计划/身份/版本绑定、权限复核、白名单、限时限输出及独立审批。原 30+ 任务、≥30% Token 降幅、质量下降≤5pp 不变；不能通过估计或更改阈值放行。失败回退推荐模式，仅可按原门禁发布功能预览。

### ADR-017 · Accepted-design：APM 分发与 compile 分离，保留指令所有权

APM 原生包使用 .apm/skills，安装输出在本次 Claude/Codex 目标为 .claude/skills 与 .agents/skills，apm.lock.yaml v4 由 APM 生成。Skill 安装不要求全量 compile；compile 的指令与生命周期执行另审。生产前在 scratch root 对写入、手工文件、hooks、漂移与回滚做验证，不对本仓库直接 compile，不使用 --force 遮盖冲突。APM 可能保护手改文件但退出 0，因此比较文件/hash 和诊断，不能仅以退出码认定部署正确。回退旧审核包/锁与生成物，不伪造锁文件。

### ADR-018 · Accepted-design：AWR 与 DSH 身份确认，保留兼容门禁

AWR 确认为本机 originoneai/awr CLI 0.7.0，项目已登记本地 Hub；使用本项目显式 CLI，不向绑定其他项目的全局 MCP 误写。任务源为 AWR 配置的 .awr/intake/work-ledger.yaml，不进入 KCE DB。DSH 为 deepseek-ai/deepseek-harness，本机 Desktop 0.2.2-rc.3；候选 0.2.3-alpha.3 独立记录，不能把新源码能力推定到旧安装。跨客户端 checkpoint/resume、DSH 知识跨读和 native/PTC Token 效果仍 Blocked；不擅自升级或修改真实用户 profile。保持 AWR unavailable 时 KCE 独立工作的原设计，A14 待完整实测。

### ADR-019 · Accepted-design（用户明确调整）：Claude 模型验收后置至另一台设备

2026-11-29，用户明确要求：“Claude Code 的模型交互部分留到最后系统开发完，我会在另一台电脑里完善和测”。本机不安装 Claude Code，不要求购买账号或准备其凭证。Claude 的模型交互、跨 Harness 双向知识闭环、真实工具加载/Token 效果和 Claude 参与的 AWR 交接，作为系统开发后的独立兼容性验收保留。

这项明确授权调整替代 docs/16 原 G0 必须先通过 Claude/Codex 双客户端的时序要求：其余 G0 基础组合、可用客户端、实际工具暴露测量路径及安全验证通过后，可进入 P0；Claude 缺账号不再单独阻止开发。当前其余 G0 未通过，不能据本决策直接放行。A03、A12、A14 的 Claude 子项仍 Not tested/Deferred，最终不能宣称 Claude 已兼容或完整多 Harness 验收通过。质量与安全标准、Token 阈值不变。另一设备需记录 OS/客户端/模型/依赖版本、固定输入、实际输出及证据 hash；发现兼容性失败时修复 Adapter 并回归，不追溯伪造早期通过。

### ADR-020 · Accepted-design：BM 首次规范化必须在审核和 Git 提交之前

[真实闭环](evidence/G0-VAULT-REPORT.md)发现 BM 1.0.0 初次索引会补写 permalink、重排 frontmatter，导致 Git clone 产生本地修改并拒绝后续快进 pull。索引不是纯只读操作；`ensure_frontmatter_on_sync=false` 仍不能禁掉 canonical permalink 补写，固定版实现也明确如此。

候选区先执行经验证的 BM 规范化，审查 resulting diff、保留 KCE id/revision/source，批准时固定最终字节，再原子发布并 Git 提交。消费者实例只索引已规范化快照；如索引仍修改正式区，应 fail closed/隔离复审，不能自动提交、丢弃或绕过批准。已发布区的 OS 写权限仍按 ADR-015 限制；不得为了 BM 启动成功扩大模型写权限。已有本地变更先检查、保留副本/明确 stash，再同步；本次合成 stash 未删除。

代价是发布前增加规范化步骤及 BM 版本约束；若无法保持已审字节稳定，选择只读 staging/index Adapter 或暂停该接入，不修改 BM 内部 DB。升级后重跑无改写/干净工作区测试。

### ADR-027 · Accepted-design：基础校验保持离线，部署配置固定域根

KCE-004 采用 `packages/kce_core` 单包、根 `specs/` 单份 Schema，先验证 Python 3.13 源码目录运行。配置文件父目录是部署域根，三个子根必须位于其中且彼此独立；拒绝路径穿越、Windows drive/UNC/ADS/设备名、歧义尾字符及越界链接。多配置检查拒绝重复域 ID 和嵌套域根。该限制使合成域配置可明确验证；需要域外存储时另行设计受信挂载映射，不直接放开绝对路径。

知识校验严格使用日期 FormatChecker 与整数 revision，只剥离 ADR-013 已验证 BM 字段。YAML 拒绝重复键，特殊结构错误转换为稳定业务错误。CLI 只返回状态/数量；发布校验的角色参数只可由受信本地调用者提供，不产生审批权限。网络供应商列表缺省为空，当前仅校验配置，不执行网络调用。

离线 CI 入口为 `ci/check.py`。用户选择暂不提交，未初始化 Git 或运行云端 CI；内容快照绑定本地输入，不能称 Git commit。wheel 分发、OS 隔离、打开文件时的 TOCTOU 防护、审批存储/CAS/access_epoch 和出口强制执行留在后续任务，不将本轮 validator 作为这些控制的替代。

### ADR-021 · Accepted-design：Markdown LF 契约与三类 hash 分开

Windows Git 系统 `core.autocrlf=true` 使 A/B 同 commit 的工作区分别为 LF/CRLF，内容相同但 raw-file SHA 不同。合成仓库声明 `*.md text eol=lf` 后，新 clone 与源原始字节一致，BM 索引及公开 reset/reindex 后仍保持干净，10/10 复测通过。

Knowledge/Capability Git 明确 UTF-8/LF 文本契约，用仓库 `.gitattributes` 而不改用户全局 Git 配置；附件等二进制不做文本规范化。raw-file SHA 用于实际文件完整性，canonical UTF-8/LF hash 用于文本等价比较，Git blob/commit 用于版本绑定，三者不可混用。旧 CRLF checkout 的迁移需先确认无本地修改并保留差异，在独立副本复验；不直接强制覆盖。不能把规范化后相同描述为原始字节相同。

### ADR-030 · Accepted-design / bounded implementation（2026-12-01）：受控 Git 批准、真实 OS reviewer 与两阶段激活

背景：ADR-015/020/025 要求正式输出与真实批准一致，BM accepted/文件只读均不足以证明权限。KCE-007 采用 Knowledge Git 内受控 JSON 策略与批准状态，拒绝把事件 DB、正文 status 或模型参数作为授权。实际 SID/euid 的域内指纹绑定 reviewer；无角色覆盖或模型可用初始化入口。

选择：独立候选 Vault 经 BM 规范化后人审精确 SHA；冻结原始草稿，保留其独立 ID/hash，正式新资产生成新 ID。跨进程 mkdir 写锁串行 CAS，读者只读原子 JSON 快照。先落 pending/epoch 撤销旧批准，再移旧正文并核实际 preimage，以 create-only hard-link 安装新正文，公开 index/read 内容和文件一致后二次 CAS active。错误、撤回及晚到索引均不能恢复旧批准；删除先墓碑，移动失败保留正文但仍失效。已登记来源绑定版本/hash，来源变更或未解析 ID 后来登记立即使旧依赖 stale；快照内 memo 与深度/节点/边预算防止图展开失控。

执行边界：不可信模型只挂 inbox；正式 Vault 仅给受信 read gateway，reviewer 独立身份。受信 reviewer 启动器和 BM 子进程使用 Python -I，BM 包版本/元数据仅在隔离子进程内发现。独立 HOME/profile/cwd，关闭更新与在线模型下载，固定版原生 ignore 默认项加 inbox/.knowledge，配置漂移拒绝。候选和 history 默认自身 `.gitignore=*`，避免未审快照被普通暂存收录；它不替代权限或 secret scan。

替代方案：正文 status 或 SQLite 授权无法解决独立写权限和索引污染；索引后才审核违反 ADR-020；自动覆盖/回滚可能丢竞争内容或复活撤回版本，均不采用。全 Vault 只读挂给模型仍可读取已撤权原文，因此不得把该拓扑当安全降级。

证据：81 项确定性 CI、真实 Windows BM 公开流程、固定无网络镜像三个 UID 的运行夹具和独立只读评审，见 [KCE-007](evidence/KCE-007.md)。初轮 CRLF、UID HOME、入口和依赖问题均保留失败日志后修复。此结论不是已认证 Harness/Windows 多用户部署、容器逃逸测试、远端 Git、全出口或 A04/A11/G1/G2 完整通过；不接真实资料、不声明 Token 收益。实际正常关闭和进程内故障不等于断电持久性认证，目录 fsync/Windows 电源故障恢复另验。

回滚：停止新审核入口，保留候选/历史/pending/墓碑，不自动重置批准或删除锁。受信人员核对文件和状态后另行修复，不用直接改 JSON 放行。版本升级、身份/挂载变化需重跑相关负测；保留 BM Adapter 可替换边界。

### ADR-031 · Accepted-design / bounded implementation（2026-12-01）：整文授权后切片，固定来源的无模型草稿组装

背景：Wiki 渐进披露不能通过 BM section/缓存绕开 ADR-025/030 的实际正文及批准检查。KCE-008 选择组合既有 Adapter：先完整 read，再识别 Markdown 二级章节，派生出口前 revalidate。保留整文 SHA、片段 SHA、revision/epoch 和 sources；缺章节只回退同一已审原文，权限/污染错误不回退。重复章节或围栏歧义拒绝，预算不足拒绝而不静默截断。

capture/distill 仅组装显式传入文字，当前子集从 1–32 个同域已审版本取来源，服务生成 derived_from revision 与 Evidence 原文 SHA。写前/写后复核，草稿状态不赋权。保留受限 scope 与敏感级别；原始外部资料另走既有 inbox 草稿流程。文本和引用仍需人审，服务不检验语义真伪或许可证。遵循固定 BM 空行格式，在生成前确定字节，不放宽审核后原文一致性。

替代：直接暴露原生章节会增加未经检查的输出面；新建章节/全文索引造成重复建设，因此暂不采用。该方案仍有整文 BM IO，后续只有证据支持才优化。暂不引入 tokenizer 依赖；UTF-8 字节为标明的保守内容预算单位，不是跨模型精确 Token 保证，元数据不计入此预算，不能据此宣称 Token 节省。拒绝超预算比截断证据更明确。

证据见 [KCE-008](evidence/KCE-008.md)：确定性负向/回归、实际固定 BM CLI/MCP 与独立评审。结论只覆盖内部服务；Router 冷知识检索、真实模型质量与完整 A05、认证 Harness/Windows 多用户和全输出面仍待后续。回滚为停止注入 WikiService、保留未审草稿，不删除数据或改写旧批准；不自动调用模型、联网、安装、发布或提交。

### ADR-032 · Accepted-design / bounded implementation（2026-12-01）：固定 BM 候选、批准后排序与未知观测

KCE-009 复用公开 bm_search 的固定 project/text/note/compact 前 30 路径，不重建全文索引。真实 FastMCP 4.1.3 structured_content 在搜索上有 result 包装，按实际契约限定解包；原生正文、标题、分数不输出。路径/ID/批准映射和完整 BM 正文验证后才参与排序，最终整批 revalidate。批准不可用失败关闭，索引不可用不从未审文件降级；缺章节仅回退同一已审全文，过期要求显式核证。

相关性词项覆盖率≥0.5 是暂未语义校准的门槛，首先按覆盖率、再按 quality/heat 的可解释分数，另保留一个不受热度影响的纯相关性槽。不会宣称概率置信或所有冷知识均召回；窗口外候选仍可能遗漏。替代独立 FTS/新模型会重复 BM 或增加依赖与不确定性，暂不引入；没有热集合独占候选，无跨域 fallback。

热度从域内有效事件实时派生，按 request/asset/revision 去重、14 天衰减、单组封顶 3；明确负反馈取消同组贡献，失败/未知和 retrieved 不加热。缺事件为未知而不是无用。当前选择实时快照避免未验证的持久聚合迁移，代价是事件量增长时额外读成本；日聚合与真实流量性能另验。错域拒绝，事件库故障仅观测降级。候选内部 read 不记录用户 read，避免曝光自强化。

retrieved result_code=unknown 明确表示准备返回尝试。事件写、撤权与客户端收包无法原子提交，权限最后复核优先，不能用这些行宣称真实交付或有效命中。真实使用/质量仍需要明确反馈；保留原有事件统计的样本与未知限制。

证据见 [KCE-009](evidence/KCE-009.md)：合成确定性测试、真实 PublicationAuthority/BM CLI/MCP 小夹具和 1,000 笔记检索诊断分别界定。预算是内容 UTF-8 字节，测试 ReadGrant 不是实际部署认证；无真实模型/人工质量/Token，A06/A12/G2 门槛不降低。实际模型/Claude 时序遵循 ADR-019。回滚为停止注入 Router/HeatService，保留批准、事件和历史，不安装、提交、推送、部署或接真实资料。

### ADR-033 · Accepted-design：能力只读快照目录与原生 APM 分发分离

KCE-010 延续 ADR-017/023，以已审 APM 0.39.1 原生安装与 v4 lock 管理合成本地包。KCE 只编译 C0 清单和审计部署，不加入版本范围解析、下载器、脚本/Hooks执行、发布系统或包管理器。Manifest 固定精确版本、来源/许可声明、正文及资源hash；目录名/frontmatter/name/version一致。必需依赖闭包在读取前检查 stable/权限，optional 校验兼容但不隐式加载；执行和预算归 Composer/Harness。

根目录尚无 Git 且用户禁止初始化/提交，当前以明确 content-snapshot 标记的 SHA256 输入版本绑定所有清单/正文/资源；不能冒充 Capability Git commit 或发布审核。受信部署程序固定域、路径、已审snapshot与权限，源/程序/父目录由部署者保护；模型不得自选或改写。catalog 含draft但不推荐执行；read_skill只放行stable快照，不从模型角色或manifest声明推导身份。重复hash检查防已观测漂移，不能替代OS隔离或全局事务。

APM audit 只支持实际已验 local synthetic Skill、0.39.1/v4和Claude/Codex目标。检查原生 deployed_files、deployed_file_hashes、deployments 的集合/目标/所有权/hash，目录行受控核验；顶层和依赖未知部署分支拒绝。实际Skill树完整扫描隐藏资源，不递归排除.git；Registry只忽略权威根.git元数据。独立评审实证两处旁路和顶层分支漏检，先补红测再修复，不将原通过测试当充分覆盖。

原生 APM 帮助命令意外显示更新提示；本轮后续用其原生PROXY_REGISTRY_ONLY拒绝更新/源探测，独立本地profile及黑洞代理；不改第三方源码、不用E2E模式、无升级。实际模型仅获授权合成Codex no-tools smoke；Claude按ADR-019后置。权限声明与容器非root/只读/无网络证据分开报告，完整认证Harness/Windows多身份/云出口仍未过，不接真实资料。

替代方案为把Registry与APM合并或用自制锁；因重复权威及执行面增大拒绝。代价为只支持已验包形态，升级/新增分支需复测，静态目录编译/每次输出扫整树有成本；100能力性能留后续基准，不声明省Token。回滚停用新内部能力入口；在scratch恢复已审源/原生旧锁并让APM重装核验，保留手工文件和历史，不自动删除或force覆盖。[实际证据](evidence/KCE-010.md)。

## ADR-051 · Proposed（2026-12-13）：按发布版本缩小检索关键路径

**目标。** 保留 Knowledge Git、既有批准权威和 Basic Memory 检索 Adapter。按查询延迟分解约束设计，重点降低批准校验及空结果处理的固定开销，同时保持失败关闭、撤权、正文与来源校验。

**成本模型。** `N` 为批准记录数，`K` 为候选数，现有候选上限为 30。单次查询分解为入口与出口、批准作用域、BM 搜索和候选处理。当前批准作用域执行两遍全量路径校验，并对部分候选操作重读控制文件。期望把全量校验成本移到发布或同步时，单次查询保留版本取证与按候选的校验成本。BM 的索引检索和索引生命周期单独测量，不能从这套模型推断索引搜索耗时与库规模无关。

**实测依据。** 原 Windows 合成夹具中，用产品路径批检查函数分别检查 100、500、1,000 条记录，每档六次，中位数约 154、886、1,409 ms。三档始终枚举同一个真实目录，改变的是验证目标数。测量用于确认增长方向，波动较大，不用于预测端到端 p95。对先前热查询逐次做单项反事实计算，假设批准作用域降为零且其他成本不变，仍需约 517–546 ms。无答案样本假设 BM 搜索降为零，仍有一条约 2,185 ms。两条路径都需端到端复测。原始回执 `runtime/kce014/search-cost-model-20261213.json`，SHA-256 `2b60d716a7f4921a6a8412670813136fe1f0fde5b966bfea5c68d562889796f2`。

**拟验证的设计。** 发布或同步在受保护的写入边界完成整库路径、审核与哈希检查，成功后原子切换已验证发布版本。只读入口按当前版本查候选批准和来源，核正文哈希，提交结果前复查版本和撤权状态。快速路径以已验证的 OS 权限或只读隔离为前提。检测到快照、授权或索引状态无法确认时停止读取，沿用安全的现有校验路径处理可证明的旧部署。BM 空结果需要独立证明索引就绪且与当前发布版本一致。先验证既有公开接口能否提供该证明，未证明前保留当前状态检查。不会直接修改 BM 数据库。

**Wiki 派生读取。** 采用随审核版本发布并可重建的 Quick 片段、章节定位、来源证据及排序词项。派生记录绑定域、发布版本、正文与来源版本和散列、授权 epoch、编译器版本。用完整已审正文生成现有排序所需词项，Quick 只承担简要输出。搜索时优先消费当前已验证的版本，遇到证据不足、冲突或缺章节时，按需补读受控证据。任一来源失效必须同步阻断依赖结果。正式内容与批准仍由 Knowledge Git 和既有发布权威维护。CLI、MCP 及各 Harness 复用同一读取服务，通过现有接口消化结果；详见 [LLM Wiki 设计](05-LLM-WIKI-DESIGN.md)。该方案参考用户提供的《从 LLM-Wiki 到 NL2LF2SQL》中的编译发布、按需证据和单一业务服务做法，KCE 的验收结果须由本项目实测给出。

**首批发布与隔离读取实现。** 发布端从候选的审核字节编译 Quick、全文词项和深层独有词项。在成功索引和回读后，把有界派生文件写入现有私有候选目录并核对完整字节。再次确认当前正文和依赖有效后，在同一次激活中把可选的 `wiki_projection_sha256` 摘要写入批准记录。撤权或删除移除当前记录的摘要引用，历史文件保留给审计。章节无法按现有规则解析或投影超过上限时保留原读取模式。新版本可以读取原有批准记录，旧版严格 Schema 可能拒绝已含新字段的记录。恢复或回滚旧版需要使用与其匹配的受审控制快照。合成环境可注入私有读取器，利用原批准流程携带摘要，在返回前验证同一候选文件、域、正文、版本、授权 epoch 和固定来源。正式 Harness 默认未启用。无摘要的旧记录沿用原有授权读取，有摘要但不可核对的文件拒绝。显式深读继续读取原正文。OS 写入边界和端到端收益继续待验。

**A06 性能路径的验证顺序。** 目标部署须先证明发布代际和实际知识根受保护。全量路径验证可以在该代际激活前完成，查询仍按当前批准代际复核授权、候选及来源。Windows 目录枚举样本表明其成本更低，旧 `DirEntry` 会保留缓存且无法验证文件身份，因此只在合成试验使用新鲜枚举。无命中路径拟使用本地公开 BM 搜索接口。发布前通过官方索引和状态接口验对应索引的集合与就绪状态，把证明与具体发布代际、固定 profile 和索引实例绑定。重建、版本变化、文件变更、索引错误或证明失效都要同步停止使用快路。没有可信证明时保留现有状态检查，准备中或损坏的索引不得报正常无命中。实际试验中，未索引和待更新均能让低层 API 返回成功空列表。

**代际交接合同。** 受信发布者在与查询者隔离的身份下构建并验证下一代，只有完整授权状态与索引证明都持久化成功才原子切换当前指针。指针绑定域、单调的发布代际、当前批准摘要及授权 epoch、已核对的索引身份和本次服务启动代际。查询入口和提交结果前各重新获取一次当前证明，期间任何无法确认、变化或撤销均丢弃当前结果，空结果执行相同终检。上一步建索引成功的时间戳或可复用的进程编号不能充当索引身份。服务重启、索引丢失或异常时旧证明失效，重新核验后签发新证明。已提交响应以提交前最后一次有效检查为边界。Linux 双非 root 身份试验仅证明读写角色和原子指针边界可实现，仍须在正式入口集成并验证跨进程撤权及保护部署。

**验收与设计取舍。** 原型依次验证版本切换、并发撤权、异常路径、损坏索引及同步失败，检查 100 和 1,000 条记录下固定候选数的增量开销。再使用冻结的 1,000 篇、33 道任务跑三轮，保持热 p95 ≤500 ms、全量 p95 ≤1,500 ms 和排序基线。增加仅有 Detail 词项命中的负例、引用冲突与撤回来源时的回退边界，同时核对 CLI/MCP 的拒绝语义一致。A12 另用真实模型上下文 Token 评估。暂不改变排序或引入模型调用。单纯缓存同进程批准结果依赖额外的同步假设，单纯加快路径枚举无法消除 BM 空结果扫描，因此均不足以独立达到目标。原型只在合成隔离环境验证，生产读路径和门槛保持原状。

**MCP 提交边界。** Windows 上的真实 MCP stdio 探针证明，`HarnessGateway.call` 返回后到响应交给 SDK 发送前，撤权可先完成，SDK 仍会发送原结果。拟以受信传输出口接收响应为提交点，使最终代际校验、向有界出口提交以及发布或撤权的代际切换具有统一顺序。出口无空间时应释放同步边界再处理失败或重验，避免阻塞的 stdout 持有发布锁。已提交响应可能随后到达客户端，客户端接收时点由进程调度和传输缓冲决定。需用真实 stdio 在提交前后分别触发撤权，同时验证并发、出口拥塞和无命中响应。当前快路维持关闭。证据见 [A06 追踪](21-TRACEABILITY.md#a06-mcp-响应发送边界)。

**跨进程协调候选。** 在同一可验证的本地文件系统由部署者预置每域协调文件，查询和受信写入进程只需读取其稳定句柄。两方都不能改写、替换或删除它，父目录同样受保护。缺失、文件身份变化或锁不可确认时停止提交，运行时不补建。知识根现有目录写锁继续约束写者。写者先获取目录写锁再进入提交协调，查询方只参与提交协调。所有改变可读性的过渡，包括待索引或隔离、激活、撤权、删除及恢复，均须遵守同一提交顺序。检查凭证与有界队列接收处于短锁内，索引、网络、stdout 以及队列等待处于锁外。已入队的响应字节不得再改变。进程退出释放协调锁后，待索引状态仍不可读，重启后的索引凭证仍须重验。Windows 本地两个同身份进程已验证只读字节锁竞争和持锁进程退出释放。独立账号的保护边界和正式入口接线需用目标部署取证。

**生产适配接口。** 正式启动器使用固定 SDK 的公开低层 `Server.add_request_handler()` 注册既有处理器，通过 `Server.run()` 运行 stdio。复用原有工具白名单、接入策略和响应格式。公开 `ListenHandler` 与内存总线保留原现代协议的订阅能力广告，查询入口没有接入业务事件发布者。Legacy 和 modern 的响应对照见追踪记录。普通意外工具异常返回通用错误，业务拒绝仍沿用既有结构。受信提交出口接入时，各请求凭证须独立于模型参数，覆盖并发、取消和超时回收。统一规定成功、拒绝与协议控制消息的容量及关闭行为。当前启动器仍使用 SDK 的原生输出流，快路保持关闭。
