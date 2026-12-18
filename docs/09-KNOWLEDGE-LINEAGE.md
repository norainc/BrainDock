# 09 · Knowledge Lineage

## 范围
P0 发布时写入显式来源及版本，P1 每周批量构建图与分析。不引入独立图数据库；SQLite adjacency table + Git diff 足够。关系边不是因果证明，推断边标 candidate。

## 输入与血缘
节点：Source、Knowledge、Wiki、Capability、Workflow；使用稳定 ID + revision/version + content hash。边：derived_from、validated_by、depends_on、implemented_by、supersedes、contradicts。方向为消费者→依赖来源；反向查询计算影响。记录 relation provenance（manifest/frontmatter/人工），缺失与循环报告，不静默修复。

## Weekly Job
1. 固定知识与能力两个 Git HEAD，读取变更集及未处理的来源检查结果；不直接访问不允许外网访问的来源。
2. 构建边索引；检测 missing ref、重复 ID、已弃用依赖、版本不匹配、关系循环、过期 review date、孤立知识。
3. 计算受影响的 Wiki/Skill/Workflow，按风险、热度、影响广度排序；冲突内容仅产生复审建议（可选模型，经授权）。
4. 输出 `reports/lineage/YYYY-Www.md` 到本域运行目录，附 snapshot hash、每项来源、目标版本、风险和建议；创建候选草稿/PR 须人工允许。
5. 保存 job_id、开始/结束、状态、输入 hash、失败项、重跑依据；同输入幂等，避免每周重复产生同一建议。

## 即时事件例外
删除、访问撤销、敏感信息、来源可信性明确失效触发即时索引/缓存失效和依赖 stale 标记；周任务不作为安全控制。Git 中已泄露秘密需要撤销凭证并按所有副本的清理策略处理，不能仅删除工作区文件。

## 验收 A15
构造 SRC→Wiki→Skill→Workflow 链；源 revision 变化后依赖报告准确、重复运行不重复建议；缺失来源和冲突不自动修正文；撤权即时 A11 验证。

## KCE-007 即时来源复核

发布时保存 `sources` 及 `depends_on/derived_from/validated_by` 关系收据。已登记来源固定 revision/raw SHA；显式 related revision 必须匹配。未登记引用保留为 unresolved，不虚构验证；该 ID 后续被登记时，旧依赖立即 stale，需重新审核。已解析来源外部变更、撤回、删除或换版，同步使依赖失效，不等每周作业。外部链接内容与许可证仍由人审核，当前不联网验证。

每次 lookup 在同一批准快照中复核依赖图及实际文件，快照内记忆已访问节点。深度 64、节点 4096、边 16384 是失败关闭预算，不是性能承诺。激活时也计入新节点深度；环或超预算不能激活。P1 图分析和影响报告仍待实施。见 ADR-030、[验证报告](evidence/KCE-007.md)。

## KCE-015 离线合成血缘周报与影响分析（ADR-052）

基于用户 2026-12-18 拍板在保留 G2 未放行标记的前提下先行离线开发：`migrations/002_lineage.sql` 与 `packages/kce_core/lineage/` 实现单域 SQLite 邻接表 `lineage.sqlite3`（WAL、`application_id=0x4B43454C`、`schema_version=1`）及 `run_weekly_lineage` / `kce job run --kind lineage`。固定知识与能力快照（有 `.git` 时强制校验顶层与干净工作树并记录 `HEAD` 与 `git diff`，无 `.git` 时显式标注 `content-snapshot-not-git-commit`），构建 `Source`/`Knowledge`/`Wiki`/`Capability`/`Workflow` 节点与显式 `relation_edges`，并将正文或 `source_ref` 匹配的非因果推断边显式标为 `confidence_kind="candidate"`（`causal_proof=false`）。

周报同时检测并上报 `missing_ref`、`duplicate_id`、`revoked_dependency`、`deprecated_dependency`、`version_mismatch`、`hash_mismatch`、`authority_file_mismatch`、`unresolved_source_now_registered`、`conflict`（含 `contradicts`）、`cycle`、`expired_review_date` 与 `orphan_knowledge`；受影响资产按风险、可选同域热度（`HeatService` 缺失/故障仅降级，`FORBIDDEN` 域越界仍失败关闭）及影响广度排序，输出 `reports/lineage/YYYY-Www.md` 到本域 `runtime_root`（无正文/秘密泄漏，已存文件哈希校验防静默覆盖）。同 `(job_kind, input_hash, schedule_bucket)` 幂等复用且不重复产生建议；绝不自动修改/发布正式资产或阻塞 `PublicationAuthority.revoke` 同步撤权。相关验证见 [KCE-015 追踪与限制](21-TRACEABILITY.md#kce-015-离线合成-lineage-周报与影响分析) 与 [ADR-052](19-ADR.md#adr-052--accepted-design--offline-synthetic-implementation2026-12-18kce-015-单域-sqlite-邻接血缘与幂等周报)。
