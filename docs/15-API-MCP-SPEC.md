# 15 · API / MCP / CLI 接口规范

这是 KCE 自定义接口，不是 Basic Memory/APM/AWR 原生命令。G0 后通过 Adapter 映射实际 API 版本。MVP MCP stdio 与 CLI 使用同一 service 层；REST 仅预留，P2 按需要开放。端点固定 domain，由认证环境提供角色，不接受模型自行指定权限。

| MCP tool | 输入 | 返回/约束 | 角色 |
|---|---|---|---|
| kb_search | query, top_k=5, budget_tokens=1500, type?, topics? | hits(id,revision,summary,score,confidence,sources), partial, reason, request_id | reader |
| kb_read | id, revision?, section=quick, max_tokens | content, revision, hash, evidence, truncated, stale | reader |
| kb_capture | title, type, content, source_refs, scope, sensitivity, idempotency_key | draft_id, status=draft；归属及路径校验 | contributor |
| kb_propose_update | id, expected_revision, changes, rationale, idempotency_key | draft_id/conflict；不覆盖正式内容 | contributor |
| kb_feedback | request_id, id, revision, feedback | accepted；证据为 self_report/explicit_eval | contributor |
| cap_discover | task, profile?, limit | C0 manifests，分页/预算 | reader |
| cap_compose | task, profile?, budget, candidate_ids? | plan_id, selected, mode, costs, limitations, dependency_order | reader |
| cap_describe | plan_id, capability_id, version, part | C1/C2 按需，重新授权 | reader |
| cap_execute | plan_id, capability_id, typed_args, idempotency_key | proxy 模式专用，执行白名单、预算、权限、超时；高风险需要批准 | executor |

默认只暴露最少必要入口（search/read/capture/discover/compose/describe；proxy 模式才增加 execute；反馈按客户端能力）。不能声称该入口列表自动减少所有其他 MCP tools 的 token。review/publish/revoke/reindex/report/jobs 通过受控本地管理 CLI，模型无审批权。

## KCE-012 已实现的受控 MCP 子集

下列为当前实际模型入口，覆盖上表同名工具的规划签名；未列出的规划工具仍未开放。使用固定 MCP SDK2.3.0，以 `python -I scripts/kce-mcp.py --config ABS_CONFIG` 启动 stdio，没有 HTTP 或任意命令转发。服务端由受信程序组合固定 BM1.0.0 CLI、PublicationAuthority、Router/Wiki 与可选 Composer。

| 工具 | 实际参数 | 边界 |
|---|---|---|
| kb_search | query, top_k=5, budget_bytes=1500 | query≤1024字符，top_k≤5，内容预算1–16000 UTF-8字节 |
| kb_read | id, revision?, section=quick, max_bytes=1500 | quick/detail/evidence/full，精确版本冲突拒绝；内容字节预算同上 |
| kb_capture | content | 完整 canonical Markdown，≤1MiB；仅draft/revision1且scope必须等于受信capture_scope；新建服务生成inbox路径 |
| cap_discover | task, limit=10 | 同内部Composer，至多20候选 |
| cap_compose | task, budget?, candidate_ids?, optional_ids?, requested_mode? | 同内部Composer；恒recommendation_only，无执行授权 |
| cap_describe | plan_id, capability_id, version | 固定计划版本正文，重新鉴权/计预算 |

所有字段严格白名单，bool不当整数，未知工具UNSUPPORTED、未知字段INVALID_ARGUMENT。capture没有自动幂等重试；确认落盘才返回persisted/draft。重复ID/路径冲突与不明写入失败必须核查现场。尚未开放kb_propose_update/feedback或通用外部source抓取。原有Wiki.capture/distill内部API仍绑定来源版本，与此原始外部资料草稿入口分开。

每个启动配置读取同目录同stem的 `.harness.json`，例如 `codex.yaml` 对应 `codex.harness.json`。策略必含且只含 `version=1,domain_id,harness,harness_version,model_provider,allowed_tools,access_epoch,capture_scope`；capture_scope为personal/company/public中固定一项。model_provider可为null（仅表示该受信绑定未使用模型，不证明离线推理），否则须在部署配置的allowed_model_providers。可选能力配置必须同时包含 `capability_source_sha256` 与完整 `capability_policy`（KCE-011契约），身份及供应商列表须一致。缺能力配置时能力调用明确UNSUPPORTED。根/后端/供应商/快照均非模型输入；这不是可信启动器或OS身份认证的替代。

成功返回 `{request_id,ok:true,data,untrusted_data:true,work_ref:null,work_state:"not_managed_by_kce"}`，失败返回脱敏稳定code；MCP isError对应业务ok。不回显底层异常/参数。单个完整JSON对象上限96000 UTF-8字节；SDK的文本和structuredContent双重表示、协议外壳与宿主上下文另外计，不构成真实Token总上限。所有工具如实标注；kb_capture非只读且不幂等，cap_compose/describe不自报幂等。动态allowed_tools过滤不等于认证native lazy；无工具执行或Token节省承诺。具体证据、版本与未验见[KCE-012](evidence/KCE-012.md)。
## CLI 提案

`kce doctor`；`kce kb search --query ...`；`kce kb read --id ... --section quick`；`kce kb capture --file ...`；`review` 独立入口见下方 KCE-007（旧 approve --draft 提案已替换）；`kce cap discover --task ...`；`kce cap compose --task ...`；`kce report --period day|week`；`kce job run --kind lineage|evolution|wiki`；`kce index rebuild`。除下方 KCE-004/006/007/015 明确子集外均尚未实现；CLI exit code 0 success，2 invalid input，3 permission denied，4 conflict，5 unavailable，6 budget exceeded。

### KCE-015/016/017 已实现的血缘、演进与周调度 CLI 与内部服务

- 受控管理 CLI：`python -m kce_core job run --config PATH --kind lineage|evolution|wiki|weekly [--week YYYY-Www] [--backfill-weeks N] [--as-of YYYY-MM-DD] [--format json|markdown] [--require-git]` 与 `python -m kce_core report --config PATH --period day|week [--date YYYY-MM-DD] --format json|markdown|html`。仅开放于受控本地管理 CLI，供外部 Task Scheduler/cron 或本地只读查看调用，不暴露为模型 MCP 工具。
- 受控审核隔离入口：`python -I scripts/kce-reviewer.py evo-list|evo-approve|evo-reject|evo-publish|evo-rollback --config PATH ...`（复用独立 OS 审核身份白名单，拒绝非隔离环境执行）。
- 受信内部 API：
  - Lineage：`kce_core.lineage.run_weekly_lineage(...)` 与 `LineageStore`，输出 `runtime_root/reports/lineage/YYYY-Www.md`。
  - Evolution：`kce_core.evolution.run_weekly_evolution(...)`、`evaluate_candidate(...)`、`bootstrap_capability_review(...)`、`review_candidate(...)`、`record_verified_deployment_anchor(...)`、`publish_candidate(...)`、`rollback_capability(...)` 与 `EvolutionStore`，输出 `runtime_root/reports/evolution/YYYY-Www.md`。
  - Scheduler / Wiki Maintenance / AWR Adapter：`kce_core.scheduler`（`acquire_job_lock`、`run_weekly_wiki_maintenance`、`run_scheduled_job`、`run_weekly_governance`、`SchedulerStore`）与只读 `kce_core.adapters.awr.AWRAdapter`，输出 `runtime_root/reports/wiki/YYYY-Www.md`；绝不自动修改或发布资产，不复制 AWR 任务状态。

### KCE-004 已实现的离线子集

源码目录设置 `PYTHONPATH=packages` 后，`python -m kce_core doctor --config PATH` 校验部署配置；`python -m kce_core kb validate --file PATH [--file PATH ...]` 只读校验 Markdown frontmatter 和重复 ID。两者均输出通用 JSON，不输出知识正文、来源值或完整配置；JSON 使用 ASCII 转义兼容 Windows 重定向。`--help` 是普通帮助文本。

配置以 `specs/deployment.schema.json` 为准，根相对配置文件父目录解析，拒绝根逃逸、嵌套/共享根和未知配置。`network.allowed_model_providers` 可显式列出供应商，缺省为空；它只供后续执行入口检查，当前无网络请求。Composer 只准 `recommendation_only`。doctor 不证明凭据、网络防火墙、文件 ACL 或各 Harness 可用。

Python 校验入口见 `packages/kce_core/validation.py`。`validate_publication` 只检查可信本地调用者提供的角色、审核者和来源，既不赋予身份，也不发布文件；不得直接绑定成允许模型自选角色的工具。持久审批记录、CAS 和 access_epoch 见下方 KCE-007。

## KCE-005 内部 Adapter（该任务交付时未作为模型工具开放）

以下KCE-005/009/010/011段保留各任务交付时的内部契约；其中“当前未开放/无新增CLI/MCP”限定当时阶段。当前对外入口以上方KCE-012白名单子集为准，内部权限/批准/预算约束未被放宽。

`BasicMemoryMCP(session, project=...)` 由受信 launcher 提供固定连接，只映射 `bm_read` 与 `bm_write(overwrite=false)`。读取强制 whole-note/frontmatter/JSON；禁止透传 BM 资源、指令或附加元数据。MCP SDK 仍由宿主连接层提供，可选依赖固定 `mcp==2.3.0`；基础安装不隐式启动 BM。

`KnowledgeAdapter(root, domain_id, backend, grant_lookup)` 的 `read(id)` 先查询受信批准快照，再比较文件、canonical id/revision/status/sources、BM 实际正文和 checksum；返回前重查批准与文件。无批准、跨域、删除、链接拒绝；字节/版本/epoch 变化返回 STALE_INDEX。BM 故障返回 UNAVAILABLE，不绕过批准降级。`ReadGrant` 是可信内部接口，禁止将其字段绑定为模型可自选参数。持久批准/CAS/access_epoch 权威见下方 KCE-007。

`create_draft(relative, content)` 只准预先准备的 inbox 下新 `.md`，draft/revision=1/非空来源；拒绝重复 ID、覆盖及链接。按 BM 1.0.0 已验证行为，写入前明确删除候选正文末尾空白，返回 `normalized` 标记（仅反映该正文规范化，非完整 diff）；结果须经后续人审。正式读不规范化字节。`state=persisted` 仅表示文件与实际 BM readback 均一致，不表示 published、applied 或任务成功。状态不明/超时不自动重试写入。默认单笔内容预算 1 MiB；当前不对外开放写 CLI/MCP。

`reconcile(root, trusted_index, require_git=True)` 检查 Git 干净状态、Schema/ID 与索引前后文件 hash；trusted_index 通过固定公开 CLI 执行索引。外部 pull/merge 由受控运维流程执行，本函数不联网、不提交、不覆盖冲突。新索引仍须由 `KnowledgeAdapter.read` 验证实际返回，`indexed` 不表示正式可见或批准生效。

## 通用响应
### KCE-011 Composer 内部 API（未开放 CLI/MCP）

`CapabilityComposer(registry, *, policy_lookup, collector=None, clock=time.monotonic, plan_ttl=60)` 只能由受信同域宿主组合；registry固定根/domain/已审快照，policy_lookup每次返回受保护实时策略，不作为模型参数。策略字段必须完整且无未知项：`domain_id,harness,harness_version,permissions,approved_capabilities,allowed_licenses,model_provider,allowed_model_providers,access_epoch`。批准映射为 `id: 精确版本`，不从manifest status推导批准身份；Harness/版本及模型出口也由部署者提供。此内部接口不是新的发布系统。

- `discover(task, *, limit=10)`：task 1–1024字符、limit 1–20（bool拒绝）；匹配C0 triggers并验证required闭包，最多20候选。返回candidates（id/version/最多512字符description/匹配触发词/cost），无C1/C2正文；响应数据主体上限16000 UTF-8 JSON字节，必要时减少候选。未获准能力不暴露在返回结果。
- `compose(task, *, budget=None, candidate_ids=None, optional_ids=None, requested_mode='recommendation_only')`：budget完整包含max_skills/max_tools/context_units/max_calls，默认3/3/4000/8，上限20/20/64000/64；零可用于拒绝，bool/负数/未知字段拒绝。候选池/optional至多20个不重复精确`id@version`，候选池仅限制根，required不受池限制；optional需选中闭包声明。输出plan_id、selected精确版本、dependency_order、source_sha256、costs、mode、reason/fallback、limitations、untrusted_data。无匹配/预算失败返回空selected、plan_id=null和no_match/budget_exceeded，不给不完整闭包。
- `describe(plan_id, capability_id, version)`：只读取当前计划已选固定版本Skill，返回Registry内容/hash/域与untrusted_data、charged_units、budget_method。计划默认60秒、上限300秒；最多128个未过期计划；进程重启后计划无效。撤权、策略任一字段变化、源漂移或过期返回CONFLICT/失败关闭，错能力/版本FORBIDDEN；实际输出超预算BUDGET_EXCEEDED，不自动重试、不截断正文。返回计划的副本不能扩权，内存锁串行预算扣减。

mode恒为recommendation_only；native_lazy/proxy_lazy请求仅安全降级，未知模式INVALID_ARGUMENT；没有cap_execute实现。预算是单计划的估计，plan JSON字节与清单估计计入compose，describe累加实际响应字节与清单估计较大值，重复读消耗调用和输出；具体估计/宿主汇总边界见docs/08。有效已选固定版本的失败正文读取计调用；未知/撤权/错版本请求不作为执行预算，不意味宿主可忽略其真实调用开销。事件callback可用EventCollector.try_record，事件故障仅degraded，最后输出仍重查权限/快照。没有模型调用或工具执行，事件unknown不能当任务成功。完整A09/A12与真实部署仍未验。

### KCE-009 内部 Router（未开放模型工具）

`BasicMemoryMCP.search(query)` 固定 bm_search 的 project/text/items=[note]/compact/page=1/page_size=30/output_format=json；兼容固定 FastMCP 4.1.3 的单层 `{result: payload}` 包装。`BasicMemoryCLI.search` 使用实际 `tool search QUERY --mode text --items note --compact --page-size 30 --project main --json --local`，均只返回 `{paths,has_more}`；未知契约失败关闭。

`KnowledgeRouter.search(query, *, top_k=5, budget_tokens=1500)` 返回 hits、partial、reason、request_id、degraded、tokens_estimate、budget_method/scope。query 长度≤1024 字符且有可检索词项，top_k 1–5，内容字节预算 1–16000；bool 不当作整数。hit 是 Wiki quick/full 响应加 relevance/heat/score/score_method，保留整文/片段 hash、revision/epoch、sources。heat 未知为 null。`read` 委托 Wiki 显式章节读取。当前仅内部 Python 接口，无新增 CLI/MCP；预算参数沿历史命名，真实单位是 UTF-8 内容字节，不是实测 Token。内部 `record_event=False` 仅关闭候选 read 观测，不影响授权检查，不作为模型权限参数。

### KCE-006 事件与报告

受信内部 API：EventStore(runtime_root, domain_id, create=False, retain_days=30)，固定 observatory.sqlite3；append(event) 返回 recorded/duplicate，重用 ID 改内容为 CONFLICT；prune() 显式逻辑清理；backup(relative) 使用 SQLite backup API 且不覆盖。validate_event 校验收紧后的 Schema、严格整数/UTC、受控结果码、事件/asset_kind 及 opaque 标识，可空字段补 null；不接受自由日志或自动截取正文。EventCollector.try_record 返回 bool，失败仅计 dropped_count；record_read 必须显式传源 domain_id，错域丢弃但不阻断合法读。无事件写 MCP/CLI。

CLI：python -m kce_core report --config PATH --period day|week [--date YYYY-MM-DD] [--format json|markdown]。默认 UTC 当日；week 是以该日为末日的 7 日。只读打开配置 runtime，缺库返回 UNAVAILABLE/5，不创建路径。JSON 使用通用响应，Markdown 固定 UTF-8，错误仍 JSON。报告只输出聚合，不含 request/asset/work_ref 或正文；SQLite 可能维护 WAL 协调文件，“只读”指不改业务事件/指标。CLI 不执行清理或迁移，写服务须显式传保留参数；指标定义和限制见 docs/07、ADR-029。

```json
{"request_id":"req-demo-001","ok":true,"data":{},"warnings":[],"partial":false}
```
错误 `{request_id,ok:false,error:{code,message,retryable},warnings:[]}`；code: INVALID_ARGUMENT, FORBIDDEN, NOT_FOUND, CONFLICT, STALE_INDEX, UNAVAILABLE, BUDGET_EXCEEDED, UNSUPPORTED, APPROVAL_REQUIRED。无权限时不暴露目标是否存在（统一 NOT_FOUND/FORBIDDEN 策略）。MCP 业务错误与协议错误区分，由 SDK 适配。

## 限额与重试
建议 query ≤ 2k chars，top_k ≤ 20，单页 ≤ 16k tokens，timeout 本地搜索 3s/读取 3s（G0校准）；写操作 idempotency_key 与 expected_revision；工具执行限时、限输出、无隐式重复副作用。先确认权限再执行；预算超限返回明确失败；取消请求不自动重试副作用。观测事件不存完整输入输出。

## KCE-007 已实现的独立 reviewer CLI

仅使用受信 Python 与固定绝对路径启动器：`python -I D:/CodeX/knowledge-capability-engine/scripts/kce-reviewer.py ACTION --config ABS_CONFIG ...`。普通 `python -m kce_core review` 拒绝；无 reviewer/actor/role 或 bootstrap 参数，不作为模型工具开放。ACTION：

| action | 必需附加参数 | 结果 |
|---|---|---|
| principal | 无 | 当前真实 OS 身份的域内指纹，不赋权 |
| list | 无 | 审核者读取记录及派生 readable/validity |
| prepare | --draft inbox/PATH.md --target wiki/PATH.md --expected-revision N | candidate_id、candidate_vault、asset id、下一 revision、sha256；更新另需 --asset-id ID --expected-checksum SHA |
| approve | --candidate-id ID --candidate-sha SHA | 人已查看精确候选后批准，实际索引验证成功才返回 active |
| revoke | --id ID --expected-revision N [--delete] | 撤权；delete 先墓碑再移动正文，失败仍不恢复授权 |

`PublicationAuthority.bootstrap` 为部署程序的受信内部 API，只准在保护目录和身份边界准备好后使用，拒绝覆盖已有策略/状态。`lookup` 供 `KnowledgeAdapter` 注入 grant_lookup；不把批准字段绑定到模型输入。`prepare/approve/revoke/status` 均核验实际 OS reviewer。list 不输出正文，但包含审核元数据和来源 ID，不能作为未授权公开端点。

`BasicMemoryCLI` 固定 BM 1.0.0 公开 `project index` 与 `tool read --json --local`，不访问内部 DB；当前解释器未安装该已验版本则 UNAVAILABLE/UNSUPPORTED，不自动安装。子进程隔离启动，独立 HOME/USERPROFILE/profile/cwd/cache；原生 `.bmignore` 在保留该固定版默认模式后额外排除 inbox、.knowledge，漂移拒绝。审核后实际 index/read 改字节或 checksum 不同即隔离。

正式读的最后复核在可选 collector 之后，作为线性化点；读取完成后的内容不能追回。未实现 Router 搜索、摘要、section 或 MCP 出口必须在后续复用相同批准检查，不能直接透传 BM。发布生命周期尚未接入 Observatory 自动事件，审核收据已保存在 Knowledge Git；不宣称全链路事件覆盖。

## KCE-008 Wiki 内部 API（未开放 CLI/MCP）

`WikiService(KnowledgeAdapter)` 由受信同域服务组合，不能接调用者自定义 backend、grant 或域。只读方法 `read(id, section='quick', revision=None, max_tokens=1500)`，section 只准 quick/detail/evidence/full；revision 正整数或省略，预算严格整数 1–16000。返回 `id/revision/checksum/access_epoch/sources/content/status/confidence/requested_section/section/fallback_reason/section_checksum/tokens_estimate/budget_method/budget_scope/truncated`。checksum 是已审完整文件 SHA256，section_checksum 是 content SHA256；truncated 固定 false，超过保守预算报 BUDGET_EXCEEDED。

`capture(relative, metadata, *, content, source_refs)`、`distill(relative, metadata, *, quick, detail, source_refs)` 返回 KCE-005 persisted/draft 结果及固定 source_refs；不是 published/applied。source_refs 是 1–32 个不重复 `{id,revision,checksum}`，必须匹配同域实际已审来源。正文为调用者提供的未验证数据；metadata 的 sources/related 由服务替换成该来源集及 derived_from revision，拒绝非空自带 related。Evidence 逐行 JSON 固定原文 SHA，不把摘要当来源证明。

`KnowledgeAdapter.revalidate(snapshot)` 为内部派生出口提供同步批准/文件复核，必须使用该 adapter 先前完整 read 的快照，不接受模型提交的快照或授权字段。Wiki 读取切片后、草稿写前/后均调用；写后错误可能留下未审草稿，调用方不得自动重试。当前暂无多源全局事务或模型生成器；极端并发仍受底层批准和 OS 执行边界约束。实际源同域与敏感保留不能替代人审许可证或部署防外传。

## KCE-010 能力内部 API（无新增 CLI/MCP）

`capability_snapshot(root: Path) -> str` 返回确定性内容 SHA256，非 Git commit/审核标记。`build_registry(root: Path, *, domain_id: str, expected_snapshot: str) -> CapabilityRegistry` 由受信同域部署程序调用，拒绝清单/正文/资源 hash、依赖或路径不一致。不能把 root/domain/expected_snapshot 暴露为模型信任输入。当前仅 skill 清单；构建不安装、不发布、不执行。

`registry.catalog() -> {domain_id, source_kind, source_sha256, capabilities}` 返回 C0 清单副本，不含 C1 正文；可包含 draft，调用者按状态过滤。`registry.read_skill(identifier, version, *, allowed_permissions) -> {id,version,domain_id,source_sha256,content_sha256,content}` 只读 stable 精确版本，检查必需依赖状态/权限；optional 不隐式加载。allowed_permissions 为受信策略的 filesystem none/read/write、network bool、database none/read-only/write。编译和每次输出重复核验完整源快照。无身份授权、OS enforcement 或精确 Token 声称，正文仍是未信任执行内容。

`audit_apm_deployment(root, *, expected_lock_sha256, expected_files) -> {apm_version,lockfile_version,lock_sha256,verified_files,scope}` 是受信部署者的只读完整生成物核验；expected_files 为完整相对路径到64位hex SHA256映射，锁hash来自审核的原生锁。当前只支持 APM0.39.1/v4、本地合成 Skill 和 Claude/Codex 目标，未知原生分支失败关闭；不负责 install、compile、执行、修复或发布。Capability Git 为权威，目录和生成物均可丢弃重建；未实现其他kind时返回 UNSUPPORTED。
