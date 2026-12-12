# KCE-014 0.174 mode-wire 独立 AI 复核

评审角色：Codex 独立只读 AI review，不是真人验收，不声称已核验底层评审模型身份。本次未运行 native、服务器、模型或网络请求，仅读取源码、报告、既有 trace/ZIP 并重算摘要；只新建本报告。

## 结论

未发现必须修或建议修。证据支持在固定 0.174 及受控 catalog 设置下观察到了两种请求形状和实际合成 MCP 调用；不支持模型质量、Token 节省、官方 native lazy 兼容认证、OS 出口隔离或 A12/G2 通过。

full 回调补测与此前有效的 lazy 观察来自不同 driver 修订，分别保留，不宣称是一次未经中断的同版双 case 性能评测。新增回调只选择唯一固定 `synthetic_042` 或旧 alias，保留 namespace，候选不唯一即不回调；CLI 只允许 full、lazy 或原两者顺序。检查覆盖此前 top-level-only 未找到工具的反例、additional_tools namespace 正例及歧义拒绝。

## 实际报告与 trace

- 新 full 报告 `KCE-014-mode-wire-0174-full-callback-20261206.json` 的独立 SHA256 为 `68bd0ea5ed775c0e556c6072d586aefbe29b6bdae4870f70fcacf30ae9164c65`。requested_modes 仅 full，exit 0、root_reaped 与 pipe_eof 为 true、两次请求；实际落盘 MCP trace 为 process-started、tools/list 100、tools/call synthetic_042，与报告一致。
- 旧 guarded 报告 `KCE-014-mode-wire-0174-guarded-20261206.json` 的独立 SHA256 为 `14a86fc49ee957060554af7543ad7302b7c0ec86709af6552e559a68b1111ae6`。其 lazy case exit 0、root_reaped 与 pipe_eof 为 true、两次请求；该 case 的实际落盘 MCP trace 同样确认 list 100 与 call synthetic_042。未因修 full 而重跑这个已完成的 lazy case。
- 旧 guarded full case 只有一次请求、list 100、没有 call；trace_complete 为 false。该未回调结果仍保留，新 full 补测没有改写它。
- 两份报告均声明 accepted=false、model_execution=false、token_measurement=false、A12 为 Not tested，未把观察成功升级为模型验收。

full 两次请求的 top-level tools 均为空；100 个合成定义位于 input.additional_tools 的 4 个顶层结构内。该摘要对象的 synthetic_names_count 为 100，记录的序列化 UTF-8 字节数为 38909。lazy 两次请求的 additional_tools 为 3 个顶层结构，初始摘要中没有这 100 个合成名称，记录字节数为 18744，但 CodeModeHost 实际仍完成了 synthetic_042 调用。

这些字节数属于 driver 对工具结构序列化后的元数据，不是模型 tokenizer 的 Token 数，不是实际费用，也不能据此计算 Token 节省率。stub 返回固定 function/custom-tool 事件与固定文本；它没有调用真实模型来决定选择或作答。两份报告不足以单独认证真实模型跨轮次知识加工具 Token 收益。

## 版本与源码关系

两份报告使用 `codex-cli 0.174.0-alpha.17`，并绑定相同 catalog manifest/full/lazy 摘要。当前原生文件实际字节摘要与报告一致：

- codex.exe：`c1ef067ded4f73a84d01bef762949b2003e0d69a12d08397b362b343c199d20a`。
- codex-code-mode-host.exe：`a7f65980038dacc55ff9eaaf3f0099a0fccad63561f011e22ef9a8635bb28dab`。

旧 guarded 源码 ZIP 的独立 SHA256 为 `4b62f1286848b37849cecb37784549e5a833e3d79e2405c83d90169eabbf5106`；其中 driver SHA 与 guarded source-verified 回执一致。独立比较该归档 driver 与当前 driver，差异限于 full 的 additional_tools/namespace 回调解析、显式单 mode 选择及 requested_modes 记录，未改变 lazy 回调、catalog 或环境限制代码。

当前被复核源码 SHA256：

- kce014_mode_wire.py：`01058d4cc4f07f84daf90513a1ab6efd0fe1f324777a0721d4577d68f6e9c829`。
- kce014_mode_wire_checks.py：`d4407c673e6388f56e244f45bfd72e21038956e0b4cb0a7c724ceb16ffb09095`。

## 必须保留的出口失败与限制

`KCE-014-mode-wire-egress-finding-20261206.json` 明确记录：早期 fresh CODEX_HOME 启动尝试自动发起 GitHub `openai/plugins.git` fetch，推翻那些尝试的 loopback-only 限定；原失败报告与 owned scratch 仍保留。该记录声明在核对 PID、父进程、exe、创建时间及精确 owned 路径后停止所属树；本复核未再次执行进程调查，亦不把下载或执行插件内容认证为已排除。

后续独立 profile、禁 plugins/recommended_plugins/remote_plugin、Git file-only、无全局 Git 配置及非 loopback HTTP 代理限制，均是配置层缓解。它们不是 OS 防火墙；当前报告不能独立证明没有任何出口尝试，不能撤销原始 outbound Fail。root PID 有界回收、管道 EOF 与进程树全面清理也是不同事实：报告仍明确没有进程树清理认证。
