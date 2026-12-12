# KCE-014 确定性 CI 覆盖映射（草稿）

日期：2026-12-06

## 证据范围

依据 `docs/evidence/KCE-014-tests-snapshot-20261205.json` 中保存的原始运行摘要与测试输出，以及下列测试源码断言整理。快照记载 exit code 0、282 tests、1 skipped；本次未重跑 CI。源码与该快照输入哈希是否一致，待主 agent 独立核对。本映射只说明已覆盖的确定性测试子项，不判定 A01/A07/A09 整项或 G1/G2 通过。

## A01：知识元数据、重复 ID 与路径边界

本次快照显示下列测试为 `ok`：

- `test_foundation.FoundationTests.test_invalid_metadata`：逐个拒绝 `revision=True`、浮点 revision、revision=0、无效日期、role=admin、非字符串 permalink、字符串形式 embed、status=published；覆盖这些非法元数据值，不证明所有 schema 字段/组合均已穷尽。
- `test_foundation.FoundationTests.test_duplicate_ids_and_no_rewrite`：两个文件含同 ID 时要求 `CONFLICT`；单文件仍可校验，并断言原文件字节未变化。
- `test_foundation.FoundationTests.test_duplicate_yaml_key_rejected`：部署 YAML 重复 `domain_id` 和知识 frontmatter 重复 `id` 均拒绝。
- `test_foundation.FoundationTests.test_path_traversal_and_windows_forms`：拒绝 `../escape`、绝对路径、Windows drive 绝对/相对路径、UNC、ADS、NUL 和 `a/../b`；接受 `a/b.md`。
- `test_foundation.FoundationTests.test_link_escape`：目录链接指向根外时拒绝解析 `linked/file.md`。
- `test_foundation.FoundationTests.test_windows_ambiguous_components`：拒绝空格/尾点/保留设备名/非法字符等歧义组件。

边界：这些是列举输入上的本机确定性断言；不等于真实文件系统/跨平台完整兼容验收，也不覆盖未列举的 schema 交互组合。

## A07：使用事件、反馈和热度重算

本次快照显示下列测试为 `ok`：

- `test_observatory.ObservatoryTests.test_idempotency_conflict_and_utc_canonicalization`：首次 append 返回 `recorded`；同事件仅时区表示不同则规范化后返回 `duplicate`；相同 ID 但结果变化要求 `CONFLICT`；库内仍只有一行，调用者原对象时间字符串未变。
- `test_observatory.ObservatoryTests.test_report_unknown_tokens_feedback_and_retrieved_not_applied`：retrieved 计数为 1、applied 为 0、有效命中率与缺失 token 用量保持 `None`，已知 token 事件数为 0；报告不泄露 request/asset 标识。
- `test_observatory.ObservatoryTests.test_report_deduplicates_feedback_and_keeps_self_report_separate`：同 request 的重复 useful feedback 按一项计；self-report 应用单独计数；加入 incorrect 后记为 conflicting feedback，命中率转为 `None`。
- `test_heat.HeatTests.test_retrieved_only_is_unknown_and_cannot_create_heat`：单独 retrieved 事件得到 `known=False` 且 heat=0。
- `test_heat.HeatTests.test_repeated_request_asset_revision_uses_maximum_contribution`、`test_same_request_keeps_only_maximum_contribution`：同 request/asset/revision 只保留最大贡献，验证预期权重。
- `test_heat.HeatTests.test_unsuccessful_reads_and_applications_never_count_as_usage`：read/applied 的 failed、unknown、denied、cancelled、timeout、revoked 均 `known=False`、权重 0。
- `test_heat.HeatTests.test_conflicting_feedback_cancels_request_contribution` 与 `test_explicit_negative_feedback_cancels_earlier_read_and_application`：冲突/负向反馈将该 request 的贡献归零。

边界：覆盖合成事件上的幂等、检索不等于应用、反馈冲突与当前快照重算规则；不是对真实 Harness 事件采集完整性、跨进程长期持久性或用户反馈真实性的证明。

## A09：依赖图、权限、预算、选择与降级

本次快照显示以下测试为 `ok`：

- `test_capabilities.CapabilityTests.test_missing_conflicting_and_cycle_dependencies`：缺失依赖、版本冲突、双向必需依赖环均要求 `CONFLICT`。
- `test_capabilities.CapabilityTests.test_permission_and_dependency_permissions_cannot_be_escalated`：父能力依赖写权限子能力时，无权限读取被拒；缺失权限字段、越权 filesystem、非法 network 值均拒绝。
- `test_capabilities.CapabilityTests.test_optional_dependency_not_implicitly_loaded`：可选依赖处于 draft 且请求权限很高时，读取父项仍只返回父项。
- `test_composer.ComposerContractTests.test_dependency_permission_and_approval_are_filtered_before_discovery`：必需依赖权限超出策略时发现候选为空且 compose 不选中父项。
- `test_composer.ComposerContractTests.test_required_dependency_closure_and_total_count_budget`：输出顺序为 dep 后 alpha；max_skills=1 容纳不了闭包时返回 `budget_exceeded`。
- `test_composer.ComposerContractTests.test_optional_dependency_requires_declared_exact_explicit_reference`：未显式指定时可选项不加载；显式精确版本可加载；错误版本拒绝。
- `test_composer.ComposerContractTests.test_unrelated_optional_cannot_be_smuggled_into_plan`：不相关 optional ID 被拒绝。
- `test_composer.ComposerContractTests.test_call_and_context_budgets_are_enforced`：max_calls=0 或 context_units=1 返回 `budget_exceeded`。
- `test_composer.ComposerContractTests.test_compose_selects_stable_minimal_order_and_is_recommendation_only`：fixture `alpha shared` 的候选选择为单项 `skill.alpha`，依赖顺序相同；结果为 recommendation_only 且不含 invoked/completed。
- `test_composer.ComposerContractTests.test_exact_candidate_pool_and_stable_tie_breaking`：候选顺序反转时结果相同，平局选 alpha；错误版本 candidate ID 拒绝。
- `test_composer.ComposerContractTests.test_budget_uses_feasible_cheaper_cover_when_greedy_winner_is_too_large`：超过预算的 combo 不选，选择 alpha+beta 可行覆盖。
- `test_composer.ComposerContractTests.test_no_match_and_budget_failure_have_explicit_fallback`：无匹配 reason 为 `no_match`；预算失败无选择、无 plan_id，且 `fallback=True`。
- `test_composer.ComposerContractTests.test_invalid_policy_domain_budget_and_model_inputs_are_rejected`：无效/跨域策略、非法预算、无效查询及 execute 模式被拒绝。

边界：这些断言验证固定合成 fixture 上的闭包、过滤、预算、平局与 fallback；没有证明广泛任务分布上的全局最优/最小能力集，也没有模型真实调用、Token 成本或实际能力执行证据。预算字段的单测不等于真实 Token。

## 仍未由此映射解决

本文件不扩展 CI 的通过含义。测试源码哈希是否与快照一致由主 agent 核验；本映射不替代 198 题模型质量汇总、真实 A06 质量门、A12 Token/质量评测、Claude 另一设备验证、G1/G2 门禁或外部设备/账户条件。


## 2026-12-07 主agent当前来源核对

`runtime/kce014-ci-currency-20261207.json`记录全部77个CI输入逐SHA核对0差；未重跑CI。`KCE-014-a01-bound-20261207.json`只读关联已有双域实际执行及同五schema/八独立volumes/私有凭证EACCES与CI列举负例，20项通过，独立只读评审重算77个CI及39个双域来源一致。A01按既定两合成Linux沙箱及列举负例范围通过；不扩为Windows账号、全A10或G1/G2认证。A07/A09仍按上文各断言范围解读。
