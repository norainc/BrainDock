# 08 · Capability Composer

## 目标与非目标
APM 负责安装/锁定/分发；Composer 是运行时选择器，不重新实现包管理，不替代 Harness 执行引擎。不为每次任务额外调用 LLM；优先规则与元数据检索，复杂任务由现有 Harness 规划。

## 算法
输入任务目标、能力 profile（可选）、预算、harness features、受信任环境权限（非模型自报）。
- 使用 C0 manifest 匹配 triggers/tags、FTS、可选语义检索；从 10–20 个候选挑选，不读取全部 C1/C2。
- 硬过滤：兼容性、状态、许可证/审批、权限、模型出口、版本；不能证明权限时拒绝。
- 展开 required 依赖，拓扑排序，检测循环/版本冲突/重复；optional 依赖只有任务要求时加入。
- 目标覆盖：选满足需求的最小集合，按相关性、历史同类任务质量、成本排序。启发式 greedy set-cover 即可；不宣称数学最优。初始默认 3 skills、3 tools、4000 context tokens、8 calls，统计包含依赖、Composer overhead 与重试；模型估算需显式标记。预算不足返回 `budget_exceeded` 与可选简化或申请提升，不暗中放宽权限。
- 输出 plan_id、chosen ids+versions、理由、依赖顺序、成本估计、mode、拒绝原因、fallback。执行按需取 C1/C2；权限在执行时再次校验，不信任旧计划。

## 三种实际模式
| 模式 | 前提 | 可宣称收益 |
|---|---|---|
| native_lazy | Harness 支持工具搜索/延迟 schema 注入且 G0 实测 | 真实 schema token 变化，调用减少 |
| proxy_lazy | Harness 仅暴露固定小型 discovery/describe/execute 工具；代理校验工具白名单及 typed 参数 | 实测代理前后模型可见 schema/token；额外轮次计入 |
| recommendation_only | 无法控制工具暴露，按需建议/选择 Skill，APM 静态 profile | 调用减少或配置精简；不能宣称初始 schema 节省 |

P0 先 recommendation_only 与原生发现 PoC；若原生不支持，必须评估 proxy_lazy 是否真正节省并安全，未过测试不得启用。MCP list_changed 不代表客户端一定动态更新；工具定义已经发给模型时选择器无法追回消耗。代理只可执行已安装、已审核、已授权工具，不接受任意 shell/path/server URL 或动态安装；执行需短时 plan 绑定、输入 schema、审计、超时、有限输出；执行高风险操作需用户/策略独立批准。

## 预算与反馈
费用模型可用 `estimated_tokens + expected_calls*call_penalty + latency_penalty`，按成功率设下限；历史反馈按能力版本/harness/任务类型分组，低样本回归默认先验。每次记录 discovered/selected/loaded/invoked/evaluated，区分成功调用与任务完成。

## 典型任务
SQL review：选 `skill.sql-review` + `tool.sql-parser`（必要时），先读取 SQL 规范 quick；不自动打开数据库或联网工具。若解析器缺失则返回静态审查或请求允许安装，不能假装已解析。对代码库任务优先 Harness 原生只读工具，不重复包装无意义工具。

## 验收
A09 依赖、权限、预算及失败降级；A12 测量全量 vs 原生/代理模式，固定任务、模型和版本；报告真实 schema tokens（若无法获取，标估计，不计节省门槛），同时任务质量、调用数、端到端耗时。G2 至少明确每个 Harness 的 mode 和实测结果；没有任一 lazy 模式通过时，核心效率主张仍未验证，不能宣称完整 MVP 效率达标。

## KCE-011 内部建议模式

`CapabilityComposer` 复用 KCE-010 Registry；只按 C0 triggers 做规则匹配，不读正文参与排序，不额外调用模型。最多20候选，贪心按新增覆盖数、增量清单成本、ID排序；每一步按完整依赖闭包和计划输出预算过滤，之后去冗余。此为可解释启发式，不保证全局最优；未匹配自然语言词义不等于语义需求已满足。required 自动展开；optional 只有精确显式请求、选中闭包有声明才加入，不自动安装。

状态、许可、当前Harness兼容性、权限与批准精确版本必须全部满足。宿主实时提供 `policy_lookup`，绑定域、Harness/版本、批准映射、许可、权限、供应商出口与access_epoch；不能接受模型或manifest自选策略。受信部署必须保护策略、程序、能力源和父目录。清单compatibility只是附加过滤，不能代替真实Harness认证。

当前所有模式请求最终都是 `recommendation_only`，响应包含限制和失败fallback；没有 `execute` 或原生lazy开关。既有Codex full/proxy smoke已证明真实工具调用和usage可观测，但代理累计输入更高、模型ID未固定，不能启用未认证的proxy或宣称省Token；Claude后置、DSH模型未验。原生lazy有真实固定版本证据后再接adapter。

默认预算为3 skills、3 tools、4000 `context_units`、8 `max_calls`。当前Registry只有Skill，tools=0仅表示未选择具体工具，不代表Skill外部调用不花成本。调用估计含一次compose、各选中节点一次describe、清单预计调用；describe每次有效计划内的读取尝试及重复读取累加，预计外部调用仍预留。当前上下文计量是完整计划JSON的UTF-8字节加清单instruction估计；describe再按实际响应字节与清单估计较大值累计，未读节点仍预留。低报清单成本不能绕过正文出口，超预算拒绝而非截断技能。

这是单计划估计预算，不是Token。之前的discovery、宿主上下文、失败响应与模型重试须由宿主另计；不宣称覆盖所有模型轮次。未来对外客户端必须汇总真实usage、知识+工具上下文和overhead，原A12门槛不变。返回数据均 `untrusted_data=true`。

计划仅进程内、默认60秒、最多300秒与128个有效引用，绑定全策略与来源快照；重启后不恢复。describe只取已选精确版本，读取与事件采集后再次核对策略、源和有效期，撤权/漂移立即失败。事件发现/选择/加载记录 `result_code=unknown`，是返回尝试，不是已交付、调用成功或任务完成；事件失败仅降级观测。当前无新CLI/MCP入口，完整A09/A12及部署认证不因组件测试放行。见 [证据](evidence/KCE-011.md)。
