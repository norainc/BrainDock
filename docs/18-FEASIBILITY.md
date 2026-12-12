# 18 · G0 技术可行性验证

## 本次执行结果（2026-11-29）

最新结论见 [2026-11-30 正式放行矩阵](evidence/G0-GATE-20261130.md)：**G0 限定放行 KCE-004 本地离线合成域基础开发**，不是完整产品或全部 Harness 认证。Obsidian/BM/Git、真实 Codex 读写、APM Skill 加载、工具/usage 观测已有实测。原生 BM 正式读视图污染失败保留；admission 16 项及真实模型 7 项闭环已通过，完整受信授权/审核/撤权仍须实现。原 [G0-REPORT.md](evidence/G0-REPORT.md)作为历史记录保留，详细失败见 [BM 边界验证](evidence/G0-BM-BOUNDARY-20261130.md)。

历史续验：[Obsidian 安装记录](evidence/G0-OBSIDIAN.md)之后，实际 UI 编辑与跨 Git/BM 读回已完成，见下方报告。Claude 模型按用户后续明确要求后置；不因旧摘要继续重复安装或请求凭据。

用户后续明确调整了时序：Claude 模型交互后置到系统开发完成后，在另一设备完善测试，见 ADR-019。其缺凭证不再单独阻止进入 P0；其余 G0 仍须完成，最终 Claude 兼容不提前宣称通过。

V02/V03 续验已完成真实 Obsidian UI→BM→Git 新副本→BM→索引丢失重建的限定闭环，10/10 复测通过；发现索引补写和 CRLF/LF 差异后新增 ADR-020/021，见 [闭环报告](evidence/G0-VAULT-REPORT.md)。仍非完整安全/模型/灾备验收，G0 总门禁保持未放行。

## 资料复核（2026-11-29，非实机验证）
| 组件 | 已有公开文档依据 | 尚未验证 |
|---|---|---|
| Basic Memory | Markdown、MCP、Obsidian 可共用目录；本地知识/索引 | 实际版本、frontmatter 保留、同步重索引、API、延迟、权限边界 |
| APM | Claude/Codex targets，依赖安装/锁文件/compile | 本机版本、APM package layout、生成路径冲突、回滚、DeepSeek |
| AWR | 持久工作状态、focused context、checkpoint/claim；暂按 originoneai/awr | 用户所指是否为此项目、版本、跨客户端真实交接 |
| Codex/Claude | Skills/MCP 接入思路 | 本机支持、动态工具 schema、真实 token 可观测性 |
| DeepSeek | 仅厂商/模型名不足以确定 Harness | 具体客户端、版本和协议 |

### 参考来源（官方项目/开发文档）
- Basic Memory README: https://github.com/basicmachines-co/basic-memory
- Basic Memory assistant guide: https://github.com/basicmachines-co/basic-memory/blob/main/docs/ai-assistant-guide-extended.md
- APM README: https://github.com/microsoft/apm
- APM compile: https://github.com/microsoft/apm/blob/main/docs/src/content/docs/producer/compile.md
- APM package quickstart: https://github.com/microsoft/apm/blob/main/docs/src/content/docs/getting-started/first-package.md
- AWR README: https://github.com/originoneai/awr
- AWR takeover: https://github.com/originoneai/agent-work-runtime/blob/main/docs/TAKEOVER.md
- OpenAI Skills: https://developers.openai.com/plugins/concepts/skills
- MCP specification (核验入口): https://modelcontextprotocol.io/specification
- Obsidian (核验入口): https://obsidian.md/

所有具体版本、许可证、安装命令、API 名称须从实际固定版本文档验证，不能照搬滚动 main。BM 工具命名可能随版本变化；不要凭旧文档猜测命令。APM 生成的锁文件不可手写假造。

## 可执行验证矩阵
| ID | 实验 | 必须记录 / 通过条件 |
|---|---|---|
| V01 | 环境清点 | OS、Git/Python/uv、Harness 安装、权限、网络、版本、许可证、固定 commit；未安装需先授权 |
| V02 | BM+Obsidian | 合成 Vault，写 note/关系/自定义 YAML；Obsidian 编辑、BM 查回；记录真实 API/索引刷新方法/字段保留 |
| V03 | Git 双目录 | 两个独立临时 repo clone，提交/拉取/冲突；索引刷新，旧版本检测，备份恢复 |
| V04 | APM | 固定一份合成 Skill 安装到 Claude/Codex；dry-run、生成目录、锁文件、重复安装、冲突及回滚；禁止污染全局 |
| V05 | Harness MCP | Claude/Codex 读写合成笔记、工具列表、技能发现；不同版本 feature matrix |
| V06 | Composer | 10+ 合成 dummy tools，比较全量、原生延迟、代理、建议模式；记录真实模型请求 schema/token 可见性、额外轮次、延迟、权限及输出上限 |
| V07 | DeepSeek | 用户确认实际 Harness 名称、版本；探测 MCP/CLI/函数调用/工具发现；不能验证标 Blocked |
| V08 | AWR | 确认项目，固定版本，合成任务跨 Claude/Codex claim/checkpoint/resume；不保存 KCE task 副本 |
| V09 | 隔离/故障 | 双域、不同凭证、路径穿越/恶意 note/撤销、网络出口、索引损坏/事件失败；授权控制 fail closed |

## 输出

最新 [Harness 续验](evidence/G0-HARNESS-REPORT.md)：V05 已有真实 Codex→BM 读回；V06 full/proxy 实际工具调用和 usage 可观测，未认证节省或 native lazy；V07 安装版 DSH probe 已测，真实模型跨读未测。ADR-024 固定 BM 原生横幅关闭配置，不引入诊断代理。后续仍按门禁逐项复核，不自动把局部结果升为整体通过。

2026-11-29 前轮状态：[G0 续验报告](evidence/G0-UPDATE-20261129.md)记录真实 Vault、APM 扩展、内核隔离与 Codex 请求观测；其中 Codex 直接启动与模型超时问题已有上方新续验结果。未验收的 DSH 模型、安全子项与产品标准继续保留，Claude 模型时序例外仅按 ADR-019。
`docs/evidence/G0-REPORT.md` 含测试日期、环境、固定版本、许可、命令及实际输出、每项 Pass/Fail/Blocked/Not tested、风险和替代方案。G0 关键失败必须修订 ADR 后才能推进；不支持 lazy 则只做功能预览或评估代理，不承诺节省 token。执行结果以报告为准，文档依据不能替代运行验收。
