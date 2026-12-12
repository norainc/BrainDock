# G0 Harness 续验：启动根因、真实读回与代理开销

日期：2026-11-29（Asia/Shanghai）。任务 KCE-001/002/003，涉及 V05–V08；为 A03/A12/A13 提供前置证据，不是这些产品验收的通过记录。承接 [上一轮报告](G0-UPDATE-20261129.md)，原始失败保留。**当前 G0 仍待收敛放行，不启动大规模功能实现。** Claude 模型验证继续按 ADR-019 后置。

## 执行结论

| 实验 | 结果 | 证据 |
|---|---|---|
| Codex 直接启动 BM 的失败诊断 | 已定位到 FastMCP 启动横幅的 Rich Windows 渲染异常 | [原位进程诊断](G0-bm-process-direct.jsonl) |
| 仅关闭横幅后直接启动 bm.exe | Pass：初始化并将 BM 12 个工具传入真实 CLI 出站请求 | [直接启动复测](G0-codex-bm-no-banner-wire.json) |
| 本地确定性 provider → Codex → BM → 返回工具结果 | Pass：2 个请求完成真实工具分发与笔记读回；没有模型推理 | [确定性读回](G0-codex-bm-read-wire.json) |
| 真实 Codex 模型 → BM read | Pass：1 次 bm_read，返回正确 ID/revision/source/marker；文件未修改 | [真实模型事件](G0-codex-live-bm-native.json) |
| 原始合成 full/proxy 模型调用 | Fail：CLI 退出 0，但工具因审批要求被拒绝 | [full 原始记录](G0-codex-live-full.json)、[proxy 原始记录](G0-codex-live-proxy.json) |
| 如实声明只读的合成 full/proxy | Pass：1 次 / 3 次真实调用，最终结果均为 2 | [full 复测](G0-codex-live-full-readonly.json)、[proxy 复测](G0-codex-live-proxy-readonly.json) |
| DSH 安装版公开 probe | Pass：BM 12、full 12、proxy 3；缺失程序正确失败；均关闭连接 | [DSH probe](G0-dsh-probe.json) |

以上结果由 [结果复核脚本](g0_harness_results.py)检查；其输出见 [结构化结果](G0-harness-results.json)。正向调用必须检查 `item.completed` 的实际工具状态、返回内容及最终答案；不以进程退出 0 或出现 turn.completed 代替业务成功。

## 启动根因与最小修正

诊断脚本在原进程调用 BM 的 CLI 入口，记录标准流句柄与未截断异常链，不替换 stdin/stdout，也不修改第三方代码。异常发生于：

`BM mcp → FastMCP run_stdio_async → log_server_banner → Rich legacy_windows_render → flush → OSError [Errno 22] Invalid argument`。

这发生在协议 stdio 会话启动前，客户端才表现为 initialize 断连。之前“协议版本”或“bm.exe launcher”两项猜测不能解释此根因。FastMCP 4.1.3 的固定版本代码公开支持 `FASTMCP_SHOW_SERVER_BANNER=false`；只增加该设置、直接运行原 bm.exe，初始化成功。诊断转发器不进入产品依赖。

后续 BM MCP 连接显式设置：

```toml
FASTMCP_SHOW_SERVER_BANNER = "false"
BASIC_MEMORY_AUTO_UPDATE = "false"
PYTHONUTF8 = "1"
```

横幅关闭是启动问题的已验证修正；UTF-8 是明确文本编码；关闭自动更新是版本治理。三者的作用不能互相混称。所有设置均局限于子进程/隔离验证环境。

真实模型复测同时复用宿主已存在的代理路由环境变量，不记录其值，不变更账号、代理或全局配置。此前 90 秒超时原样保留；本次成功不能单独证明旧超时一定由代理缺失造成，瞬时网络差异尚未排除。

## 真实共享知识读回

模型调用的服务器仅允许 bm_read/bm_search；实际只调用 bm_read，读取的仍是合成 draft，不能把它解释成已完成 publication 审核。返回与 Obsidian/Git replay 完全对应：

- ID：`KB-G0-OBSIDIAN-001`；revision：2；sources：`SRC-DEMO-001`。
- 标记 `G0_OBSIDIAN_UI_EDIT_20261129` 存在；状态正确返回 draft。
- checksum：`0d2ed41ba826187f6a869ebef6a5d3dfa3f0055d3bdb81f38b6d88b0dd7771ca`，与重放记录及实际文件一致。

本次任务 usage 为 input 69,131、cached input 56,192、output 136。它是累计任务用量，包含客户端上下文和工具输出，不是这篇笔记或 schema 的独立 Token 计数。没有实际写入、reviewer 发布、Claude 反向链路或 DSH 模型参与，A03 仍未整体验收。

## Composer：代理可执行，但节省并不自动成立

先运行的工具未声明只读属性，被 CLI 原有 `never` 审批策略拒绝。已审查的夹具只有整数运算和静态 schema 查询，无文件/网络/子进程行为；后续仅在 `--read-only` 夹具模式中如实声明 readOnlyHint/idempotentHint 等元数据，未改变审批策略、沙箱或授予额外权限。工具注解只是路由提示，不能代替 OS 权限和受信发布。

| 正向 smoke | 实际工具序列 | 累计 input tokens | cached input | output tokens | 端到端秒 |
|---|---|---:|---:|---:|---:|
| full | dummy_00 | 44,110 | 33,280 | 51 | 11.847 |
| proxy | discover → describe → execute | 89,446 | 77,824 | 136 | 13.617 |

单一任务明确显示代理额外轮次可能增加累计输入。缓存命中不同，CLI 使用默认模型选择且事件未给出可核验的最终模型 ID，输入请求也不是严格等长，故这些数据不能作为同模型、30+ 任务、三轮 A12 对照或总体退化结论。不能将累计 input 扣减 cached input 后当作“模型可见上下文”再宣称节省。

先前实际 schema 的 12→3 观测仍成立，但它只说明暴露面缩减。A12 的 ≥30% 中位数降幅、质量下降≤5pp 不变，当前没有通过证据。原生 lazy 尚未实测；recommendation_only 是无节省承诺的降级。正式测量需显式固定模型 ID、客户端/上下文版本、同任务策略及缓存条件，覆盖发现输出和所有轮次开销。

Responses namespace/function_call 的格式按 [OpenAI 官方工具发现文档](https://developers.openai.com/api/docs/guides/tools-tool-search)核对；这里的本地 provider 只是确定性测试替身，不冒充模型。

## DSH 实际安装版，而非候选源码能力

从本机 `app.asar` 读取公开包和已安装运行代码，用 ASAR 内 SHA256 integrity 核对提取内容，保存 [源码索引](G0-dsh-runtime-source-index.json)。包版本为 0.2.2-rc.3，MCP client 依赖 JS SDK 2.2.0；实际运行 Node v24.21.0 / Electron 44.7.0。MIT 来源与候选 0.2.3-alpha.3 保持区分。

通过随应用提供的 Electron Node 模式调用安装包公开导出的 `probeServer`，只传合成配置、不加载真实 profile/账号。该 API 本来用于一次性连接、列工具和关闭，不会注册到 live tools。full/proxy/BM 均发现预期工具；不存在的程序得到 connect 阶段失败，closeConfirmed 全为 true，未修改安装目录或用户配置。

这补齐了 V07 的实际发现能力证据。它不证明 DSH profile 注册、原生/PTC 请求暴露、模型跨读、撤权或 Token 效果；A13 真实模型子项仍 Not tested，不能声称已支持 DSH 全流程。

## 门禁与下一步

本轮关闭“Codex 直接 BM 启动失败”和“真实调用/usage 路径不可用”两个已知问题，未消除完整产品验收项。下一步以 docs/16 的 G0 定义逐项复核剩余**可行性阻塞**与 G1/G2 的**实现后验收**，避免把未实现的全部产品功能误当 G0 前置，同时禁止以阶段划分豁免安全。

优先补 DSH 实际注册/读回与 native 模式的可观测性；明确 Private Git 实测仅为本地 bare 的访问边界，真实远端 provider/凭证策略另作记录；整理 V01–V09 放行矩阵与 P0 限制。AWR checkpoint 只记录进展，不替代源码绑定、测试或完成判据。未形成明确放行记录前，KCE-004 仍不启动。

复现入口（需既有固定环境，使用新的证据文件名保留历史；真实模型会产生用量）：

```text
runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_codex_wire.py --bm --no-banner
runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_codex_wire.py --bm --no-banner --call-read
runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_codex_live.py bm-read --native-no-banner
runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_codex_live.py full proxy --existing-network-route --read-only-tools
runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_harness_results.py
```

回滚只需恢复原子进程配置/夹具代码；不删除旧失败记录，不降级为对正式区开放写权限，不回退到自动更新。本轮没有产品功能代码、远端推送或第三方安装。
