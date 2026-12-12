# 验收证据目录

最新结论见 [G0-GATE-20261130](G0-GATE-20261130.md)：限定放行本地离线合成域基础开发，不等于产品验收通过。原 [G0-REPORT.md](G0-REPORT.md)及失败保留，后续任务见 [G0-NEXT-TASKS.md](G0-NEXT-TASKS.md)。原始 JSON 保留命令、输出、版本与失败复测；`sources/` 保存官方来源/哈希及上游许可材料，原文版权属于上游作者。

历史续验：[Obsidian 1.15.1 安装与 Claude Code 认证边界](G0-OBSIDIAN.md)；后续真实 UI/BM 闭环证据见下文。

最新续验：[Obsidian/BM/Git 真实闭环](G0-VAULT-REPORT.md)，10/10 限定复测通过；初轮失败保留，G0 整体尚未放行。

本轮正式追加：[隔离、APM 与真实 Codex 请求](G0-UPDATE-20261129.md)。沙箱 68 项、APM 10 项通过；Codex 请求 schema 已观测，直接 BM 启动失败及模型超时保留，未宣称 Token 节省。

最新：[Harness 启动修正与真实调用](G0-HARNESS-REPORT.md)。Codex 已直接启动 BM 并由真实模型读回同一笔记；DSH 安装版 probe 通过；full/proxy 真实调用及 usage 已测，单任务代理累计输入更高，未宣称 A12 通过。原始审批拒绝、启动失败和超时均保留。

持续推进的暂停点见 [G0-CONTINUATION-20261129](G0-CONTINUATION-20261129.md)：新增独立评审、MCP-only 出站工具观测、DSH CLI 配置核查及隔离 Linux 依赖准备。Linux BM MCP/受限读写和真实 Skill 发现仍未执行；用户清除持续目标后已保存 checkpoint，不代表 G0 完成。

每个验证/验收创建独立文件，写明 ID、日期、环境、版本、固定输入、实际执行命令（脱敏）、预期结果、实际输出、Pass/Fail/Blocked/Not tested、缺陷、回滚及后续建议。不要复制公司数据、凭证或原始会话。`g0_*.py` 是隔离合成验证脚本，不是产品实现；安装与夹具在被 ignore 的 `runtime/g0/`。
