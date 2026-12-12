# KCE-014 0.174 合成质量结果独立 AI 复核

评审角色：独立只读 AI review（Codex）。本报告不是人工评审，不声称已核验底层模型身份。仅此报告获准新建；未修改生产代码、冻结输入、原始结果或聚合器。

## 结论与范围

未发现必须修或建议修。独立读取全部 198 份实际答案与原生事件，并自行检查输入、引用及评分条件；未调用聚合器或评分 helper 的通过布尔作为结论依据。19 组独立核验及另行执行的恢复时序核验均通过。

仅支持同一冻结版本下的合成精确 ID、连续原文引用、弃答及冲突标注结果。真人评审仍为 **Not tested**；不自动通过完整 A06、A12、G1 或 G2，不证明一般任务质量、知识加工具 Token 节省或完整端到端延迟。

## 受信证据

- 聚合报告：`KCE-014-quality-independent-0174-20261206.json`；SHA256 `be3809812f664c3a07094f5da890dea0133333ff8706c27ae566bbbd81857370`。
- 冻结包：`runtime/kce014/quality-independent-20261206T040928Z`；prepared manifest SHA256 `2d77cb48f91c5b2002cd680d2aac12c92152cee18053b69f77586159fda82bac`。
- recovery map：`runtime/kce014-quality-recovery-map-20261206.json`；SHA256 `66c3627912fd8c9a75a81530cdfbc66d39c7a8acfe9d13ba7462fec119e7ee6b`。
- 原 33 题 SHA256：`41a8f74d44d8fac9fb1baac284f05a43b05ef6ef9fdedb5d0e0ec404caef6d23`。独立比较确认任务仅改变批准 ID 映射，未删题、改查询或改 expected。
- 原检索报告 SHA256：`011cf3379d1348861eb9de7579bdf1b564ae68dd0c3e4c8404c4bcb933403748`；评分上下文与其完整相等。

## 全量内容与事件核验

逐份重新解析原生事件中的唯一最终 JSON 答案，核对 opaque 标识、完整 expected ID 集合、ID 去重、一对一引用、弃答及冲突布尔。每条引用均为对应提供证据中的非空连续原文，并包含查询；提供证据又与冻结正式笔记正文对应。另从笔记的 `review_after` 与固定日期 `2026-12-05` 重新检查适用集合，未以缓存的 `quality.passed` 代替检查。

共核对 138 个正例答案、60 个空 ID/空引用的弃答答案及 150 条引用。6 个冲突答案均引用了查询对应的 affirmative 与 negative 两方证据；6 个多候选答案均保留两个正确 ID。冲突答案包含在正例数量内。

| 轮次 | BM full | KCE quick | BM 减 KCE 的正确率差 |
| --- | ---: | ---: | ---: |
| 1 | 33/33 | 33/33 | 0 pp |
| 2 | 33/33 | 33/33 | 0 pp |
| 3 | 33/33 | 33/33 | 0 pp |

198 个 job 键完整且唯一，原始目录仍保留全部 198 个原槽结果文件。每个实际使用结果的文件 SHA 均与报告对应行一致。198 个 prompt 精确对应固定指令、固定日期、opaque 标识、原查询及该系统冻结证据；不含 evaluator 的 expected 或原任务类别字段。

各原生事件均含唯一完成 turn 与最终消息，未发现 error、turn.failed 或 agent_message/reasoning 之外的 item 活动。实际使用答案全部属于 `codex-cli 0.174.0-alpha.17`，请求模型均为 `gpt-6.1-sol`；未混入旧 0.173 cohort。独立精确比较完整命令参数，包括 medium、read-only、ignore-user-config、禁工具、禁 web、consumer 目录和输出 schema。

202 个冻结输入文件及 4 个冻结源文件 SHA 全匹配。逐结果核验 runner 源摘要；恢复结果另核实际 recovery driver/aggregate 源摘要。实际命令所指的同一原生运行目录中，两文件当前字节 SHA 分别为：

- `codex.exe`：`c1ef067ded4f73a84d01bef762949b2003e0d69a12d08397b362b343c199d20a`。
- `codex-code-mode-host.exe`：`a7f65980038dacc55ff9eaaf3f0099a0fccad63561f011e22ef9a8635bb28dab`。

## 单次 quota 恢复与开销

原 job159 SHA256 `d8825bbf7ea99fe79b836ec1e14ace1906899bde50b5250cf2170afcbd104d42` 仍保留；事件仅为 thread.started、turn.started、error、turn.failed，无答案、usage 或工具 item。仅此槽由显式 map 选择另目录结果，替换结果 SHA256 `351c434fdbe3fe7b1b9a52cf9c4ad404e888aa07b02dbf6005a9a35738ad3af7`。

独立核对 receipt 原始时间及消息与原失败一致；恢复 started 时间晚于带时区 reset，完成时间晚于 started，root 退出确认、无生命周期错误且后置核验无错误。恢复实际执行者标为 recovery driver，原 runner 摘要仅作为冻结契约引用。原失败未覆盖，也未用恢复成功掩去暂停与执行顺序变化。

因此本 cohort 为 **199 次 native attempt、198 个计分答案**。原 quota usage 缺失保留为未知，未填零。逐题完整 native usage、两系统各 99 题的既定 input/cached-input/output 汇总与中位数均独立重算一致；原生额外字段 `cache_write_input_tokens` 和 `reasoning_output_tokens` 仍保留在每题 usage 中，未擅自与其他维度相加。延迟中位数仅重算 model invocation，不能解释为含检索、Composer、暂停或编排的端到端性能。

## 执行边界

本次只执行本地 Python 读取、SHA、原生事件重新解析及独立条件重算；未执行 CLI、模型、服务器或网络请求。未重跑成功答案、错误答案或 quota 恢复。
