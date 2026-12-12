# KCE-014 A04/A05 确定性 CI 覆盖映射

日期：2026-12-07

## 证据口径

基于 `docs/evidence/KCE-014-tests-snapshot-20261205.json` 的原始 `stderr` 测试输出和当前测试源码逐断言整理。该快照为 exit code 0、282 tests、1 skipped。下文只映射列出的确定性合成测试；源码与快照输入 SHA 是否匹配当前源码由主 agent 单独核验。本映射不把整项 A04/A05 标为 Pass，也不表示真人审核或 OS 身份认证已验。

## A04 发布权、草稿、CAS 与审计来源

### 有快照输出且由断言支持的有限子项

- `tests/test_harness.py:38-42`，`HarnessTests.test_unknown_tools_and_authority_parameters_denied`：传入 `publish`、`review`、`cap_execute` 等未开放工具要求 `UNSUPPORTED`；向 `kb_read` 伪造 reviewer、role、grant、backend、source hash 等额外 authority 参数要求 `INVALID_ARGUMENT`。CI 快照对应测试输出为 `ok`。这验证网关工具/API边界，不是对任意真实模型提示行为的保证。
- `tests/test_harness.py:104-116`，`HarnessTests.test_capture_only_draft_no_path_or_approval`：MCP capture 返回 persisted draft，authority lookup 仍为空，立即读取被拒；传入 wiki 目标路径被拒；将内容 status 设为 `verified` 的 capture 返回失败。CI 输出为 `ok`。
- `tests/test_foundation.py:69-76`，`FoundationTests.test_draft_and_publication_boundaries`：`validate_agent_draft` 对 status=`verified` 返回 `FORBIDDEN`；contributor 不能 publish、空 reviewer 和空 sources 被拒；仅约束正确的 reviewer 输入可通过验证器。CI 输出为 `ok`。该验证器测试不等于真实审批者身份认证。
- `tests/test_publication.py:49-55`，`PublicationTests.test_principal_from_os_not_environment_username`：改写 `USERNAME`/`USER` 后当前 principal 不变，并检查其 `os-` 加 64 位十六进制形式；换 domain 得到不同 principal。CI 输出为 `ok`。
- `tests/test_publication.py:57-66`，`PublicationTests.test_unapproved_and_wrong_os_reviewer_refused`：未批准 draft read 被拒；把 review allowlist 换成错误 OS 指纹后 prepare 返回 `FORBIDDEN`，且 published 路径尚未创建。CI 输出为 `ok`。
- `tests/test_publication.py:68-83`，`PublicationTests.test_publish_sources_lineage_and_grant`：显式测试 helper 执行批准后才得到 active/read grant；断言发布 ID 与 draft ID 不同、发布前无 grant、读取源ID、状态中的 source_refs、reviewer_ref、draft_id 与冻结 draft SHA。source_refs 本例明确为 unresolved。CI 输出为 `ok`。这是测试进程中显式调用 approve 的合成流程，不是真人审核记录。
- `tests/test_publication.py:85-94`，`PublicationTests.test_candidate_and_original_draft_checksum_cas`：prepare 后改候选正文或原 draft 正文，approve 均为 `CONFLICT`；最终正式目标不存在。CI 输出为 `ok`。
- `tests/test_publication.py:96-113`，`test_update_cas_and_old_file_preserved` 与 `test_two_prepared_updates_only_one_can_publish`：expected revision/checksum 匹配时更新到 revision 2、access epoch 增加、旧正文留在 history；重用旧 candidate 冲突。两个相同基线的并发 candidate 中只允许一个成功，另一个为 `CONFLICT`。两项 CI 输出均为 `ok`。
- `tests/test_publication.py:194-196`，`test_cli_has_no_actor_or_role_override`：CLI `review approve --reviewer admin` 返回参数错误退出码 2。CI 输出为 `ok`。
- 相关闭环断言还见 `tests/test_publication.py:115-138`（索引失败不激活、不复活旧 grant；索引改写 quarantine；index 中撤权不能被覆盖）和 `tests/test_publication.py:221-249`（观察期间撤权阻止输出、来源撤权使依赖内容立即失效；未解析来源后来注册也要求重新审核）。这些测试在快照中出现，最终套件结果为成功。

### A04 尚未由这些断言证明

- OS principal 测试证明当前进程身份派生与环境变量不可伪造，未证明审核者是独立真人、第二 OS account 或组织身份系统认证。
- source/reviewer 记录在固定 synthetic publication fixture 有断言，但 publish fixture 的唯一来源为 unresolved；这不能证明所有已解析来源类型、来源 revision 更新及人工 reviewer 脚印在完整真实审批链中均完整。
- 网关拒绝公开的 `publish/review` 工具与 authority 参数，不能替代对真实模型所有工具路由、外部 Harness 行为的认证。A04 整项仍待主 agent 将本地证据、受信 reviewer/source CAS 场景及运行时边界逐项绑定。

## A05 Wiki 分段读取、回退、引用与过滤

### 有快照输出且由断言支持的有限子项

- `tests/test_wiki.py:46-50`，`WikiTests.test_unapproved_and_revoked_never_return_sections`：未知 ID 被拒；撤销后 quick/detail/evidence/full 四种读取都拒绝。CI 输出为 `ok`。
- `tests/test_wiki.py:52-58`，`test_external_change_and_backend_poison_are_refused`：backend 返回伪造正文/checksum 时得到 `STALE_INDEX`；正式文件外部改动后读取被拒。CI 输出为 `ok`。
- `tests/test_wiki.py:60-71`，`test_sections_have_distinct_hashes_and_provenance`：默认读取返回 quick 段，正文不含详细段；断言整体 checksum、section checksum、source ID、字节预算方法和未截断状态；另显式读取 evidence 段并检查来源 ID。CI 输出为 `ok`。没有正向调用 detail section。
- `tests/test_wiki.py:73-80`，`test_invalid_revision_and_budget_are_refused`：非法 revision、错误 revision、非法预算、full 超预算及未知 section 参数均被拒。CI 输出为 `ok`。
- `tests/test_wiki.py:82-99`，`test_missing_section_falls_back_to_approved_body`：经批准的正文没有 Wiki 分段标题时，默认读取返回 `section=full`、`fallback_reason=section_missing`，且包含批准正文。CI 输出为 `ok`。这是“缺分段”的全量回退，不是 cold query fallback。
- `tests/test_wiki.py:101-111`，`test_fenced_headings_are_not_sections_and_duplicates_fail`：代码围栏里的标题不被抽成 section；重复标题及未闭合围栏抛出 `KCEError`。CI 输出为 `ok`。
- `tests/test_wiki.py:113-137`，`test_capture_and_distill_create_only_drafts_with_source_versions` 与 `test_source_contract_and_versions_fail_before_create`：capture/distill 产物为 draft 且无 grant；派生元数据保留来源 ID、`derived_from` revision 和 checksum；缺失、重复、错误 revision/checksum 或未批准来源会在写入前拒绝。CI 输出均为 `ok`。
- `tests/test_wiki.py:139-178`：capture 期间撤权仍留下未批准 draft、不返回 grant；非法输出路径/生成标题注入/降低敏感级别被拒；section 提取后撤权不返回内容；依赖来源撤权后依赖 Wiki section 被拒。对应测试名为 `test_revocation_during_capture_preserves_unapproved_draft`、`test_invalid_target_and_generated_section_injection_refused`、`test_sensitive_source_cannot_be_downgraded`、`test_revoke_after_section_extraction_refuses_output`、`test_dependent_wiki_section_refuses_revoked_source`，均出现在 CI 快照中且套件成功。
- `tests/test_router.py:23-31`，`RouterTests.test_router_unapproved_revoked_and_pollution`：候选集合混入根外路径和 inbox 路径时只返回批准命中；撤权后旧路径结果为空，reason=`no_match`。CI 输出为 `ok`。
- `tests/test_router.py:68-75`，`test_router_expired_requires_explicit_evidence`：过期条目不进入普通搜索结果且 reason=`evidence_required`；按 ID 读取 evidence section 可返回 source 文本。此断言覆盖 expired 状态，不等于 deprecated 状态过滤。CI 输出为 `ok`。
- `tests/test_router.py:101-138`，`test_router_exploration_slot_and_retrieved_does_not_heat`：六个相关热门项目之外仍把相关冷项目保留在前五命中中；冷项目 heat 仍未知，retrieved 事件不被计作 read/applied。CI 输出为 `ok`。这是冷知识排序保留，不是“cold knowledge 全量回退”。

### A05 尚未由这些断言证明

- 本快照明确正向读取 default quick 与 evidence；没有正向 `section="detail"` 调用。`full` 正向结果只出现在“章节缺失回退”用例，未覆盖普通显式 full 与快速查询间的引用比较。
- 没有 query 被判为 cold/no-match 后触发 full-body fallback 的测试。冷项目保留在相关搜索前五不证明冷查询回退。
- 测试覆盖 unapproved、unknown、revoked、expired、inbox/根外路径过滤；测试源码中未发现 deprecated/弃用状态 fixture，不能声称此过滤已测。
- 对缺失 section fallback 的断言只固定 `fallback_reason=section_missing`；没有验证更多缺章节组合、引用集合变更后所有 section 的版本/hash 输出一致。
- A05 整项仍为 Not tested。若主 agent 的当前源码哈希核验确认快照匹配，应保留上述已覆盖子项，避免重复这些确定性回归；只补 detail 正向读取、cold-query full fallback、deprecated 过滤和未覆盖的引用/版本组合。

## 范围限制

测试为本地合成文件、临时 PublicationAuthority、Fake `FileBackend` 和受控 event store；未调用模型、未使用真人 reviewer、未认证 OS 多账号或企业系统。本报告只依据现有快照与源码静态断言，不是 A04/A05 整项或 G1/G2 验收。
