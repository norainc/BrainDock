# 07 · Knowledge & Capability Observatory

## 数据流
Router/Composer/Adapter → 本地事件写入（短事务，失败计数）→ SQLite → 增量热度/日聚合 → 排序及每周治理报告。P0 只需 CLI Markdown/JSON 报告，不建设图形界面。事件按域存储，无个人/公司共享日志或集中遥测；多个人设备热度初期允许不同，后续可审核同步去标识聚合。

## 事件字典
| event_type | 解释 |
|---|---|
| knowledge.searched | 发起请求 |
| knowledge.retrieved | 候选被返回（每知识/版本） |
| knowledge.read | 明确读取章节 |
| knowledge.cited | 输出引用，有来源证据 |
| knowledge.applied | 实际使用（明确反馈或自报） |
| knowledge.feedback | useful/not_useful/incorrect |
| knowledge.missed | 无足够结果（可标 unknown） |
| knowledge.updated | 发布新版本/撤销 |
| capability.discovered/selected/loaded | 发现、选择、加载分别计数 |
| capability.invoked/completed | 调用、工具执行完成，不等于任务成功 |
| task.evaluated | 测试或明确人工反馈 |
| system.degraded | 索引/代理/事件等故障，不记敏感正文 |

统一 event_id、request_id、domain、harness、asset_id/revision、occurred_at、evidence_kind (`observed/self_report/explicit_eval/unknown`)、latency_ms、tokens_in/out（可空）、result_code。幂等 event_id；不记录 query 原文、完整参数、代码、工具返回或用户标识；缺失为 null 不是 0。仅接受可信域内事件，限制字段长度。样例见 specs/event.schema.json。

## 热度算法（初始）
对合格应用/引用/明确有用事件使用指数衰减：`weighted_usage=sum(weight*2^(-age_days/14))`；权重建议 explicit useful=3、applied=2（自报降低）、read=0.5、retrieved=0，按 request_id+asset_id 去重并封顶。`heat=clamp(log1p(weighted_usage)/log1p(20),0,1)`；初始 hot≥0.75, warm≥0.4；未知数据不视为无用。每日更新，hourly 可选；人工 pin 与热度分开，过期/撤销不因热度例外。避免热门结果自反馈，保留冷知识探索和相关性门槛。

## 指标定义
- effective_hit_rate = 有明确证据相关且可用的检索任务 / 有有效反馈的检索任务；报告 feedback coverage 与总任务数，未知不计成功。
- hot_hit_rate = 有效命中任务中至少使用一个查询时 hot 知识的比例。
- recall@k、nDCG@k 来自标注评测集，而非线上曝光量。
- latency_p95 = 实测请求耗时分位数（不含生成，分冷/热），报告样本量。
- context_tokens = 实测模型输入中知识+能力描述增量，无法分离则标估计及方法。
- active_capabilities_per_task、tool_calls_per_task、task_success_rate（明确验收）、cost/task（可空，分模型和任务类型）。

## 运维
### KCE-006 已实现的基础子集

固定单域 observatory.sqlite3 使用 WAL、domain/application_id/schema_version 校验和初始迁移。输入及持久行均验证；禁止自由 payload、正文、任意结果字符串。opaque 标识不等于 DLP，受信生产者必须提供非敏感 ID；work_ref 只接受 work- 加 32 位小写 hex，不开放模型任意日志工具。

EventCollector 的 recorded/duplicate/dropped 计数仅在本进程内存，故障不递归记原文。知识 read 在授权及内容复查后可选产生 harness=kce 的 observed 事件，显式传源域，错域丢弃；观测失败不改变授权结论。保留期默认 30 天，受信 API 可配 1–3650 天；准入截至未来 5 分钟，过旧重放拒绝，幂等限定保留窗口。prune 只显式逻辑删除，不后台清理、不保证 WAL/空闲页/备份安全擦除。

基础报告按 UTC 日或截至该日的 7 日窗口从原始事件重算。retrieved/applied 分列，自报应用单列；有效命中仅计算同窗口 searched 且有 explicit_eval useful/not_useful/incorrect 的去重 request，矛盾反馈排除并计冲突。task_success_rate 仅使用无矛盾的 explicit_eval task.evaluated ok/failed。缺反馈/usage 为 null，已知零为 0；p95 是事件级 nearest-rank，不冒充请求性能验收。报告只描述捕获样本，不推断丢失事件覆盖。

完整日聚合/heat/评测和 Harness 生产者绑定仍在后续任务，不将 A07/A10 整项标 Pass。见 [实测与限制](evidence/KCE-006.md)。

### KCE-009 热度与 Router 事件

`HeatService(store, domain_id).snapshot(as_of)` 从域内保留事件实时派生 `(asset_id, revision) -> HeatValue(known, weighted_usage, heat)`，不另建持久索引；lookup 对无合格观测返回 known=false。半衰 14 天，explicit_eval/useful=3，observed/ok applied=2，self_report/ok applied=1，observed/ok read=0.5。按 request+asset+revision 取最大衰减贡献并封顶 3；任一明确负反馈取消同组贡献，包括此前 read/applied；retrieved、失败或 unknown 不构成有效使用。保留已知零与未知区别，Router 将未知 heat 输出 null。错域拒绝、未来事件拒绝；库缺失/损坏/未来行由 Router 明确 heat_unavailable 降级，只用相关性。当前没有每日持久聚合任务或跨设备共享热度。

Router 使用同一 request_id 记录 searched、逐资产 retrieved、无结果 missed；不记录原 query/正文。retrieved 的 result_code=unknown 表示准备返回的尝试：事件、权限撤回和客户端收包无跨系统原子事务，最后复核可丢弃已准备结果，因此不能用这些行推断真实送达率、应用率或有效命中。权限仍在观测后最后复核；失败仅加 events_unavailable，不放宽批准。候选与 quick 内部读取不产生 knowledge.read，避免曝光自反馈；显式读取沿既有 read 事件。日/周基础报告的 retrieved 计数须按此尝试口径解释；真实反馈/usage 未出现时仍未知，完整 A07 不标 Pass。

建议原始去敏事件保留 30 天、日聚合 180 天（可配置；公司按政策）；数据保留与清理执行后报告。日聚合按 UTC 日期+domain+asset+revision 去重幂等，晚到数据回算最近 3 天（初始值）。周报输出热门、缺口、过期、未用工具、质量/成本变化；小样本标不确定；避免只因少量调用就推荐删除能力。事件 DB 损坏可从备份恢复；缺失事件不影响知识权威源。

### KCE-019 离线合成 Observatory 只读 UI 与中心同步门禁

`packages/kce_core/observatory/ui.py` 与 `kce report --format html` 直接复用 `build_report` 作为唯一指标来源，输出零外链、HTML 转义、自包含的只读静态仪表盘（不新增常驻服务，不复制正文或跨域事件）：
- 完整保留 `null`（渲染为 `Unknown (null)`）、`feedback_coverage`、`conflicting_feedback_requests` 与 `retrieved_events` / `applied_events` / `applied_self_report_events` 分离口径；并在 `<script type="application/json" id="kce-observatory-data">` 内嵌与 CLI JSON 逐字段一致的指标快照。
- 错域访问一律 `FORBIDDEN`；`observatory.sqlite3` 缺失或损坏时通过 `build_ui_model_safe` 显式降级为 `status="degraded"` 且绝不伪造 0 值。
- 可选中心同步载荷（`prepare_center_sync_payload`）默认关闭（未显式授权返回 `FORBIDDEN`），仅导出最小域内聚合计数，绝不含 `event_id`/`request_id`/`asset_id`/原文。**G2/G3 仍未放行**。
