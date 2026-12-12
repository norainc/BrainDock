# Codex 启动任务（复制以下内容）

你负责 Knowledge & Capability Engine (KCE) v0.1 的工程落地。先阅读 AGENTS.md、README 和 docs/00–21，检查一致性；这是一套产品设计基线，不是已完成系统。

第一轮仅执行 G0：
1. 检查本机 OS、Python/Git/uv、已安装 Harness 版本及权限；识别 DeepSeek Harness 的具体实现。不要改变公司环境，不要未经授权安装。
2. 查阅官方资料并锁定 Basic Memory、APM、AWR、MCP SDK、Harness 的候选版本、许可证、运行方式。按 18-FEASIBILITY 逐项用隔离临时目录和合成数据验证；记录实际命令、输出、版本、耗时、风险，不伪造测试。
3. 优先验证：Obsidian 与 Basic Memory 共用 Markdown；Git 同步后索引刷新；Claude/Codex 互读；APM 安装不污染项目指令；原生工具发现或 MCP 代理是否减少真实模型工具定义；AWR 仅保存任务状态；公司域凭证无法访问个人域。
4. 输出 `docs/evidence/G0-REPORT.md`（结果 Pass/Fail/Blocked/Not tested），必要时更新 ADR 与设计。对阻塞给出替代方案，不能将未测能力标记为通过。
5. 更新 21-TRACEABILITY 及任务计划，提出首个 P0 任务和验收方式。G0 通过之前不写功能代码；不要一开始建立复杂 Web UI、向量库或独立调度平台。

后续按 G1–G3 推进，每个任务有测试与证据；通过 AWR 记录实际工作状态（仅在已验证安装后）。优先支持 Claude Code 与 Codex，DeepSeek 具体能力确认后适配；不支持延迟加载时提供明确降级，不能把推荐模式当成真正节省上下文。
