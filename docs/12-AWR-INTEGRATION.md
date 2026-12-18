# 12 · AWR 集成与边界

AWR 已经 G0 核实为 originoneai/awr，本机 CLI 0.7.0；本项目已登记本地 Hub。官方仓库及真实 CLI 支持 source-first work state、依赖、focused context、session claims/checkpoints；不代表任意会话内部状态可迁移。跨 Claude/Codex 交接仍待实测，见 [G0 报告](evidence/G0-REPORT.md) 与 ADR-018。

## 所有权
| 信息 | 权威系统 |
|---|---|
| 目标、任务、依赖、检查点、会话 claim、验收证据 | AWR |
| 项目代码及专属 ADR/PRD | 项目 Git |
| 可复用知识、长期经验、方法论 | KCE Knowledge Git |
| Skill、Tool、Workflow 定义 | KCE Capability Git |

不开发 Context Package，不保存 AWR 任务列表、会话快照或重复 handoff 文件。项目长期经验在用户许可后可由 KCE capture 生成草稿，引用项目仓库及可选 `work_ref`（不含内部数据）。

AWR source-first 所配置的本项目 `.awr/intake/work-ledger.yaml` 是工作权威源，不是 KCE 知识/事件库中的任务副本。只有实际工具绑定到本项目时才可写；本次全局 MCP 绑定其他 ledger，因此项目操作使用显式本地 CLI，不混用项目身份。

## 互操作
Harness 先从 AWR 获取任务/检查点 → 按目标调用 KCE search/compose → 运行任务 → 将验收证据和检查点写入 AWR → 将独立可复用知识提交 KCE inbox。AWR 与 KCE 各自执行权限校验，不交换凭证。KCE 不解析任意 AWR 内部数据库、不调用未验证 CLI 命令。

P0 G0 验证一个合成任务跨 Harness 的工作状态延续、KCE 不重复持久化任务状态；AWR 不可用时 KCE 仍可检索/选择能力，明确 work_ref absent。P1 可实现显式 Adapter（版本固定，允许读取 opaque work reference 和记录外部 evidence link），不得增加 Context 编译器或调度引擎。

## 验收 A14
AWR 存 work id/状态，Claude 执行一阶段后 Codex 按 AWR 恢复；两个客户端访问同一 KCE 知识/能力。检查 KCE 只存可选 opaque work_ref，无工作任务副本；关闭 AWR 后检索仍可用。跨域 work_ref 不可关联；不成功标 Blocked/Fail。

## KCE-012 实测子项

实际 AWR0.7.0 在项目 runtime 内独立合成工作根初始化，先审核原生预览，再按 fingerprint 接受；仅该根的 ledger 是其工作权威源。未注册 Hub、未改主项目任务。两个无模型 CLI 调用者通过 owned session、checkpoint、interrupted end、resume 新 session/claim 恢复合成检查点，最后结束释放 claim。它验证 AWR 原生连续性，不冒充 Claude/Codex 模型跨客户端交接。

移除 KCE 子进程可找到的 AWR 命令后，实际 stdio→Router→BM 查询仍有已审命中。KCE 无 AWR 依赖、数据库访问、任务镜像或调度器；响应 work_ref=null、work_state=not_managed_by_kce。合成 AWR 来源留在其独立 `.awr`/ledger 中，KCE 的知识/能力/事件运行根不保存检查点文字。主项目 AWR 来源在实验前后 hash 不变。实际收据见 [KCE-012](evidence/KCE-012.md)；完整 A14 的 Claude 阶段仍 Not tested。

## KCE-017 只读 AWR 适配（离线合成）

`packages/kce_core/adapters/awr.py` 提供可选只读 `AWRAdapter`：仅调用公开 `awr status --json` 提取 opaque `work_ref`（拒绝非法格式与跨域 `domain_id`），绝不读取 AWR 内部数据库或复制检查点/任务列表；AWR 缺失或调用失败时降级返回 `awr_status="unavailable", work_ref=None`，不影响 KCE 周治理独立运行。
