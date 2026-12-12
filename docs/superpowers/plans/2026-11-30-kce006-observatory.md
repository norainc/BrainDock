# KCE-006 · 脱敏事件基础实施计划

目标：落实 docs/07/14 的本地单域事件采集、SQLite WAL/初始迁移、event_id 幂等、明确保留期、离线基础 JSON/Markdown 报告。依赖 KCE-004；验收 A07/A10 的基础子项，完整日聚合/heat/eval、OS 隔离、发布撤权仍留后续任务。

沿用已批准设计和用户继续授权，暂不提交。仅合成资料及已审核依赖；不联网、不安装、不部署，不存 AWR 任务副本。主 agent 负责存储路径、域、脱敏与迁移；独立 review-code 只读评审。

## 文件及接口

- `packages/kce_core/observatory/events.py`：`validate_event(event, domain_id)` 校验现有 Schema，严格整数/UTC、opaque 标识、有限 result_code 和事件类型/asset_kind 对应；补齐可空字段为 null，返回副本。拒绝任意 payload，不将异常正文写入日志。
- `specs/event.schema.json`：显式收紧 ID 形状、时间长度、result_code 枚举及 work_ref opaque 格式；保留现有两个示例兼容。opaque 约束不等于秘密检测或匿名化；仅允许受信生产者提供非敏感 ID，不开放模型任意日志工具。
- `packages/kce_core/observatory/store.py` 与 `migrations/001_observatory.sql`：固定 runtime 内文件，拒绝路径链接；持久 domain/schema_version/application_id 绑定。显式 create，已有陌生/未来版本拒绝，不擅自迁移或覆盖。短事务 WAL，绑定 SQL；相同 event_id/相同 canonical 内容为 duplicate，内容不同为 CONFLICT。SQLite 错误转稳定错误码，不保存原文。
- 显式 `prune()` 按配置 30 天（可调）删除过期合成事件；没有后台清理。接收窗口与保留窗口一致，过旧/明显未来事件拒绝，避免过期 ID 无限重放。幂等保证限定为保留期内。备份只调用 SQLite backup API，目标不可覆盖；完整加密与灾备留 KCE-013。
- `EventCollector.try_record(event)` 失败只计数和返回 false，不阻止已通过授权的知识读；无原文日志。可信知识 Adapter 成功读后可选接入 collector，产生最小 observed read 事件；拒绝读不因事件故障放行。
- `packages/kce_core/observatory/report.py`：从保留原始事件只读计算 UTC 日/周基础报告，不保存第二套日聚合/任务状态。返回事件数、去重请求、retrieved/applied 分列、反馈覆盖、明确反馈成功率、未知/冲突反馈、token 已知覆盖与事件级 p95。没有反馈/usage 时为 null，不将其当成功或 0 Token。完整 heat/排名由 KCE-009 实现。
- `cli.py` 增加 `report --config PATH --period day|week --date YYYY-MM-DD --format json|markdown`；只读打开既有事件库，不初始化缺失库，不接受任意 DB 路径/域。JSON 使用统一响应，Markdown 只输出聚合数据；错误仍为 JSON/稳定退出码。
- `tests/test_observatory.py`：先失败负测，实际临时 SQLite、锁/坏库/域/版本/链接、隐私拒绝、幂等冲突、UTC、保留窗口、备份、指标分母/null、CLI 和知识读降级集成。

## 验收顺序

1. AWR 认领并消费当前 KCE-006 上下文、保存 checkpoint。
2. 先证明新模块缺失导致测试失败；固定禁止字段/类型/域、幂等冲突、已损坏/锁定存储、未知版本和越界等用例。
3. 实现最小采集与 WAL 初始迁移，验证不产生敏感 SQL/异常文本、同域独立库、短事务幂等。
4. 实现按 UTC 的基础报告与显式保留、SQLite backup；缺反馈/Token 不伪造指标。报告仅依据选定窗口内事件，跨窗口关联不推断。
5. 接入可信 read 事件，测试 DB 不可用时读仍成功、权限拒绝仍拒绝。CLI 子进程验证 JSON/Markdown、错误码、缺库不新建、跨域不读。
6. 全量 CI、独立评审与主 agent 复核，保存命令/实际结果/输入快照；更新 docs/07/14/15/19/21、README、AWR。未完成模块不标完整验收；不创建云端 CI、UI 或调度器。

回滚：停止注入 collector，保留事件 DB/备份供人工核查；不自动迁移或删除已有真实数据。用户要求本项目暂不提交，不生成 Git commit。
