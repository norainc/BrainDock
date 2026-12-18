# 10 · Skill Evolution

## 目标
基于真实执行反馈优化现有能力，避免重复下载与无控制自我进化。周期每周；P0 收集可追溯版本事件、P1 实现分析及候选发布流程。

## 周期流程
- 聚合按 capability/version/harness/task_type；比较成功率、上下文 token、调用数、延迟及明确反馈，注明缺失、样本量、分布差异。至少 10 个同类有效样本才做自动排序建议（初始值），不足报告观察项。
- 检测重复能力、低成功率、高开销、长期未使用、过时知识依赖、权限变化。长期未使用不直接删除；区别冷门但必要的能力。
- 生成候选变更：精简 SKILL.md、引用 Wiki、改 optional 依赖、合并或拆分。附现有版本、理由、回滚、预期影响及风险等级。
- 在独立 branch/worktree 测试，固定模型/Harness/数据/版本；确定性检查（schema、依赖、权限、恶意输入、脚本测试），模型评价（同一评测集、重复运行、人工盲评）分别报告。
- 候选版本质量不得低于约定门槛；不允许新增未批准权限。通过后人工批准、更新 SemVer/CHANGELOG/APM lock，再发布；失败关闭候选，旧版本保持可用。

## Eval 数据格式
case_id、task_type、input_fixture、expected_behavior、must_not、expected_artifact、metrics、baseline_version、harness、model、evaluator；使用合成/许可样本；不保存真实公司任务原文或客户数据。确定性测试必须可离线复现，模型评测需审批预算。

## 验收 A16
同一组任务测试旧版与候选；故意提高权限/降低正确率的候选被拒绝；无审核不能发布；能恢复旧锁定版本；报告清晰区分工具执行成功与任务成功。

## KCE-016 离线合成实现边界
- `packages/kce_core/evolution/`（`EvolutionStore`、`run_weekly_evolution`、`evaluate_candidate`、`bootstrap_capability_review`、`review_candidate`、`record_verified_deployment_anchor`、`publish_candidate`、`rollback_capability`）与 `migrations/003_evolution.sql`、`specs/eval-case.schema.json`。
- 聚合严格按 `(capability_id, version, harness, task_type)` 分组，显式分离工具执行成功（`capability.completed`）与任务成功（`task.evaluated` + `explicit_eval`）；有效样本 `< 10` 仅标为 `observation_only=true`，不参与自动排序建议。
- 周报检测重复触发、低成功率、高开销、长期未使用（区分冷门但必要资产）、过时/撤权知识依赖与权限漂移，仅输出带理由、预期影响、回滚方案与风险等级的候选记录至本域 `evolution.sqlite3` 与 `reports/evolution/YYYY-Www.md`，绝不自动修改或发布能力包。
- 确定性 Eval 在独立隔离目录校验 `eval-case.schema.json`、版本递进、权限闭包、恶意指令、`must_not` 与任务质量门槛；无授权模型环境时 `model_eval.status="not_tested"`，绝不伪造模型评测结论。
- 审批、发布与回滚均要求受控 OS 审核身份（`.capabilities/review-policy.json` 或 `.knowledge/review-policy.json`）通过独立隔离入口（`scripts/kce-reviewer.py`）执行；发布更新 `CHANGELOG.md` 并通过 `audit_apm_deployment` 校验锁定部署，失败自动恢复基线；回滚按已验锚点幂等恢复旧版能力与锁定清单。
- 当前为离线合成代码与确定性验证（A16 确定性闭环已验）；**G2 仍未放行**，真实模型盲评与生产调度由后续门禁与 KCE-017 承接。
