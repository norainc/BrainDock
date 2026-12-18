# 14 · 数据模型

Markdown/YAML 与 Git 为权威；下述 SQLite 为 KCE 派生索引/运行记录，不复制 BM 内部表。单实例绑定一个 domain，表中 domain 用于校验而非隔离唯一措施。时间 UTC ISO8601，ID 稳定、版本明确。使用 migrations/ 与 `schema_version`，升级前备份。

| 表 | 主键/字段 | 来源及规则 |
|---|---|---|
| knowledge_index | asset_id PK, revision, path, hash, type, domain, status, confidence, summary, review_after, indexed_at | Git/Markdown，唯一 path/id；只索引已审可用版本 |
| knowledge_sections | asset_id+revision+section PK, start/end, tokens_estimate, hash | 章节派生定位，读取校验 hash |
| knowledge_topics | asset_id+topic PK | YAML 标签 |
| relation_edges | from_id+from_ver+type+to_id+to_ver PK | 显式来源；目标缺失可记录，P1分析 |
| capability_index | capability_id+version PK, kind, description, status, manifest_hash, source_ref, permissions_json, cost_json | 能力 Git、稳定版本 |
| capability_dependencies | capability_id+version+dependency_id PK, version_constraint, required | 检查 DAG |
| capability_compatibility | capability_id+version+harness+harness_version PK, mode, status, tested_at | PoC/实测证据 |
| event_log | event_id PK, request_id, domain, occurred_at, event_type, asset_id, revision, harness, evidence_kind, result_code, latency_ms, tokens_in, tokens_out, work_ref | append-only；可空字段不伪造 0 |
| daily_metrics | utc_day+asset_kind+asset_id+revision+harness PK, counts_json, coverage, p95_ms | 日聚合，可重算 |
| heat_index | asset_id PK, score, tier, calculated_at, algorithm_version | 当前版本有效，更新/撤权失效 |
| job_runs | job_id PK, job_kind, input_hash, status, started_at, finished_at, output_ref, error_code | 幂等 unique job_kind+input_hash+schedule_bucket |
| review_records | review_id PK, asset_id, revision, decision, reviewer_ref, evidence_ref, timestamp | 权威审批应写入受控 Git 元数据；此表为索引 |
| runtime_state | key PK, value | access_epoch、last_indexed_commit、schema_version |

索引建议：event_log(request_id, event_type)、(asset_id, occurred_at)、(occurred_at)、knowledge_index(status,type)、heat_index(tier,score)；FTS5 可选（G0 检查 SQLite build）；敏感数据不另复制全文，读取按 hash 与 ACL。

## 一致性
写入草稿使用 atomic rename + file lock；发布需 expected revision，发生冲突返回 conflict；Git commit 与 DB 无跨系统事务，使用 pending_index 标记与启动时 reconciliation。索引旧 revision 不返回为当前；事件在独立事务写入失败不阻止安全读。索引重建从固定 Git snapshot 执行，原子交换，保留回滚，撤权发生时即使重建也不得恢复已拒绝项。

## 事件 Schema
KCE-006 使用独立固定 observatory.sqlite3，不与权限权威混用。migrations/001_observatory.sql 创建 event_log、deployment 域单例及 schema_version=1；application_id=0x4B43454F。新库须受信程序显式 create，报告不初始化库；未知/未来版本及非 WAL 拒绝，不自动迁移。正常采集只 INSERT，显式 prune 才 DELETE；无任意 payload。SQLite backup API 写独立不可覆盖目标，不等于加密备份或完整恢复。DB/sidecar/备份链接拒绝，OS 隔离与打开文件竞态仍需部署认证。daily_metrics/heat 等未来表尚未实现，报告当前直接从原始保留事件计算。

`specs/event.schema.json` 定义 MVP wire contract；`domain` 为部署域 ID，`asset_kind` 为 knowledge/capability/system，revision string 兼容知识整数和能力 SemVer。事件不得带未知任意 payload。字段数量及长度有限；落库校验和幂等。指标表不是权威知识；按保留策略清理。示例仅合成数据。

## KCE-007 批准权威格式

`specs/publication-state.schema.json` 冻结 `.knowledge/publications.json` version=1：domain_id、单调 access_epoch、按 id 的 records 和追加 reviews。record 绑定 candidate_id、路径、revision、raw sha256、该资产 access_epoch、状态、reviewer_ref、reviewed_at、原 draft_id/sha256、sources/related/source_refs。状态为 pending_index/active/quarantined/revoked/deleted。`reviews` 保存每次受控转换的记录快照；它属于当前受控 Git 元数据，不是防管理员篡改的远程审计服务。

独立 `.knowledge/review-policy.json` version=1 固定域及 reviewer 指纹白名单。候选目录保存 candidate.json、原始 draft.md 和已规范化独立 Vault。正式 id 与 draft id 分开。JSON 重复键、未知字段、跨域、异常整数、重复路径与未来版本拒绝；8 MiB 元数据上限，超过时禁止继续写。索引中的 review_records/runtime_state 若实现只能派生，不可覆盖该权威。当前无自动历史压缩或迁移，达到预算需受信维护方案。

## KCE-015 血缘派生库（`lineage.sqlite3`）

`migrations/002_lineage.sql` 在本域 `runtime_root` 下创建独立 `lineage.sqlite3`（WAL、`application_id=0x4B43454C`、`user_version=1`、`schema_version=1`、`deployment` 域单例校验），拒绝符号链接/junction、错域或未知版本；不与 `observatory.sqlite3` 混用，不复制知识正文或修改 Basic Memory DB。表结构包含：
- `job_runs`：以 `WHERE status='completed'` 的部分唯一索引强制 `(job_kind, input_hash, schedule_bucket)` 幂等，同时保留失败记录与 `output_sha256`（用于周报文件 CAS 校验）。
- `lineage_nodes`：按 `job_id` 记录节点快照元数据（`node_id`, `node_kind`, `asset_type`, `version_or_rev`, `content_sha256`, `status`, `authority_state`, `relative_path`, `review_after`, `exists_flag`）。
- `relation_edges`：按 `(job_id, from_id, from_ver, edge_type, to_id, to_ver)` 建邻接表与反向索引 `(job_id, to_id, from_id)`，记录 `provenance` 与 `confidence_kind`（`explicit` / `candidate`）。
- `lineage_recommendations`：以稳定 `recommendation_key` 哈希去重，保证同周期重跑不重复产生同一复审建议。

## KCE-016 演进派生库（`evolution.sqlite3`）

`migrations/003_evolution.sql` 在本域 `runtime_root` 下创建独立 `evolution.sqlite3`（WAL、`application_id=0x4B434545`、`user_version=1`、`schema_version=1`、`deployment` 域单例校验），拒绝符号链接/junction、错域或未知版本；不与 `observatory.sqlite3` / `lineage.sqlite3` 混用，不保存知识原文或任务原文。表结构包含：
- `job_runs`：以 `WHERE status='completed'` 部分唯一索引保证 `(job_kind, input_hash, schedule_bucket)` 幂等，记录 `output_sha256` 用于 `reports/evolution/YYYY-Www.md` CAS 校验。
- `evolution_groups`：按 `(job_id, capability_id, version, harness, task_type)` 存储样本量、`observation_only`、工具执行与任务评测分离指标及分位数统计。
- `evolution_candidates`：以稳定 `candidate_key` 去重演进候选，记录 `approval_state`、`deterministic_eval_status`、`model_eval_status`、`permissions_changed`、`diff_json`、`rollback_plan_json` 与审核人指纹。
- `evolution_eval_runs`：按 `(eval_kind, input_hash)` 幂等记录确定性 Eval 与独立 `model_eval` 状态、拒绝原因及基线/候选指标对比。
- `capability_deployments`：记录已验基线锚点（`action="anchor"`）、发布（`publish` / `publish_failed`）与回滚（`rollback`）收据及 `idempotency_key`。

## KCE-017 调度与 Wiki 维护派生库（`scheduler.sqlite3`）

`migrations/004_scheduler.sql` 在本域 `runtime_root` 下创建独立 `scheduler.sqlite3`（WAL、`application_id=0x4B434553`、`user_version=1`、`schema_version=1`、`deployment` 域单例校验），拒绝符号链接/junction、错域或未知版本；不复制 AWR 任务状态或知识原文。表结构包含：
- `wiki_job_runs`：以 `WHERE status='completed'` 部分唯一索引保证 `(job_kind, input_hash, schedule_bucket)` 幂等，记录 `output_sha256` 用于 `reports/wiki/YYYY-Www.md` CAS 校验。
- `wiki_candidates`：按稳定 `candidate_key` 去重增量 Wiki 维护候选（`stale_source`、`expired_review`、`oversized_wiki`、`missing_sections`）。
- `schedule_runs`：记录各周治理任务执行次数、最终状态、错误码与可选 opaque `work_ref`，供外部 Task Scheduler/cron 审计与失败告警。

## KCE-018 企业治理与审计链库（`enterprise.sqlite3`，离线合成）

`migrations/005_enterprise.sql` 在本域 `runtime_root` 下创建独立 `enterprise.sqlite3`（WAL、`application_id=0x4B434550`、`user_version=1`、`deployment` 域单例校验），与个人观测库完全物理分离，不保存原始正文、查询或明文身份标识。表结构包含 `access_state`（单调 `access_epoch`）、`revoked_tokens`、`revoked_principals`、`document_acls` 与 SHA-256 哈希链 `audit_log`（`prev_hash` / `entry_hash`）。
