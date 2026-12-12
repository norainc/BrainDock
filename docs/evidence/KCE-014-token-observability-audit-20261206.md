# KCE-014 Token 可观测性本机事实审计

原任务日期：2026-12-06；续查日期：2026-12-07。

## 已安装模型目录字段

读取 `runtime/kce014/native-modes-0174-20261206/bundled-models.json`。模型 `gpt-6.1-sol` 的相关实际字段和值为：

| 字段 | 值 |
|---|---|
| `tool_mode` | `code_mode_only` |
| `supports_search_tool` | `true` |
| `experimental_supported_tools` | `send_user_message_async`, `clock` |
| `apply_patch_tool_type` | `freeform` |
| `web_search_tool_type` | `text_and_image` |
| 顶层 `code_mode` 字段 | 不存在 |

该目录共 14 个模型。`supports_search_tool=true` 为 14 个；13 个标为 `tool_mode=code_mode_only`；1 个没有 `tool_mode` 字段（`gpt-5.5`）。实际目录里没有 `tool_mode=direct` 且 search 为 true 的组合，也没有名为 `code_mode` 的布尔字段。该结果仅描述此固定 CLI 目录快照。

## 本机 Tokenizer 与 SDK 元数据

统一虚拟环境 `runtime/g0/venv` 的 Python 为 3.13.14。只用 `importlib.metadata` 读取包元数据：

- `tiktoken` 未安装。
- `tokenizers` 0.23.3 已安装，包内为通用 tokenizer 实现代码；虚拟环境内未找到 `tiktoken` 资源、GPT 模型词表或 tokenizer 配置资源。这个库本身不能据此确定 `gpt-6.1-sol` 的 tokenizer/计数规则。
- `openai` 3.60.0 已安装。静态包文件包含 `openai/resources/responses/input_tokens.py` 的 `InputTokens.count`，其请求路径是 `/responses/input_tokens`，响应类型含 `input_tokens`。这是 SDK 暴露的服务端计数 API 入口，不是已执行结果；此审计没有调用它。
- Host Python `D:\Program\python.exe` 也是 3.13.14；其环境未安装 `tiktoken`、`tokenizers`、`openai` 或 `transformers`。

因此，本机发现通用 tokenizer 软件包和一个 SDK 服务端计数方法，但未发现可据此对 GPT-6.1 本地精确分词的模型资源或离线入口。没有对未知库做 import/执行，也没有检查凭据。

## 已存的 Native wire 形状证据

读取 `docs/evidence/KCE-014-mode-wire-0174-full-callback-20261206.json` 与 `docs/evidence/KCE-014-mode-wire-0174-guarded-20261206.json`：

- 固定环境是 Codex CLI `0.174.0-alpha.17`、`gpt-6.1-sol`，报告声明 model execution 与 token measurement 均为 false，A12 为 `Not tested`。
- 捕获的 full 请求摘要包含 100 个合成工具名，记录 JSON UTF-8 字节数 38,909；摘要不逐字段保留完整定义。
- guarded lazy 的服务器trace为tools/list=100；该次请求additional_tools含3个顶层包装项、0个合成工具名，字节数18,744，不能把服务器清单100误作请求100个定义；同一记录显示synthetic tool `042` 的MCP call。报告记录是 stub/wire 形状，未运行模型生成。
- guarded full 请求记录 list 100；guarded lazy 请求记录 list 100 并 call `synthetic_042`。单独 full-callback 记录里 full 也有 list 100 和 call `synthetic_042`。这些 trace 仅确认对应请求/回调形状，不包含模型返回或 usage。
- 上述 38,909/18,744 是序列化请求字节，不是 Token。现存摘要记录定义数、数量、形状、哈希和合成名称统计，没有原样保存完整请求工具 schema 字段；无法据这些摘要确认 `defer_loading` 在每个定义上的精确值或证明其被模型端按预期处理。

## 待主 agent 核验的具体点

1. 对照固定 CLI 的完整受控 catalog 原件与摘要，确认每个 full/lazy 工具定义中的 `defer_loading` 字段和值；现有摘要不足以回答。
2. 若要测真实模型 Token，需产生固定同模型真实调用的服务端 usage 或获准的计数 API 结果，并把完整 Harness/tool schema 与调用参数绑定。当前 wire 形状、MCP stub call 和字节数不能替代该证据。
3. 当前本地包元数据未提供 GPT-6.1 离线 tokenizer。SDK `InputTokens.count` 是否可用于这组具体模型、工具定义和请求形状，需由真实获准调用结果确认；此审计不据静态 SDK 存在推断其适用性。

本审计不构成 A12、A06 整体、G1 或 G2 验收结论。
