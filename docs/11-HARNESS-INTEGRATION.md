# 11 · Harness 接入与分发

## 适配策略
| Harness | 指令/能力入口（待版本核验） | 知识接入 | Composer |
|---|---|---|---|
| Claude Code | CLAUDE.md / Skills / MCP | BM 或 KCE MCP | 原生延迟加载优先；实测，不支持则 proxy/recommendation |
| Codex | AGENTS.md / Skills / MCP | BM 或 KCE MCP | 同上 |
| DeepSeek Harness | 已确认 deepseek-ai/deepseek-harness；本机 Desktop 0.2.2-rc.3 | 公开SDK/bridge跨读已测；live profile注册与模型跨读未测 | native/PTC/lazy 未验，维持 recommendation_only |
| 其他 | capability adapter | 同一协议 | feature detection |

先在个人临时工作区验证 Claude 与 Codex；不默认修改用户全局配置。生产 P0 优先暴露 KCE 的受控读写接口；直接连接 BM 可能绕过草稿审核、权限和事件采集，仅 PoC 或受信任人工环境可用。审核者使用独立入口，模型没有 publish 权限。

## APM
使用 APM 管理经审核包的依赖、安装、锁定、更新与目标生成。官方支持 Claude/Codex target；DeepSeek 未确认。先记录 `apm --help` 和 target list，再按固定版本文档操作。生成目标文件与源定义分离，检测冲突、手动修改与所有权；不覆盖本项目 AGENTS.md，生成前后 diff，必要时独立安装目录；CI 从锁文件复现。APM 安装不等于运行时动态加载。

## Adapter contract
`detect_features() -> {mcp, skills, native_lazy, observed_token_usage, work_ref}`；`install_plan(profile, target) -> dry_run`；`configure_mcp(domain, endpoint)`；`discover/select/load/execute` 视支持能力；`collect_event` 最小记录。所有 adapter 记录版本、OS、支持状态和实测日期。

### 多 Harness 架构评估（2026-12-12）

设计方向是业务能力原子化、Harness 接入插件化。搜索、按版本和章节读取、草稿写入及能力推荐各自提供可独立测试的契约。授权、审核、版本复核和即时撤权由同一核心统一保障。MCP/CLI 提供通用接入，客户端适配负责启动配置、工具呈现和原生能力映射。工具按使用场景暴露，读取操作在一次调用中完成授权和返回前复核。

当前的独立工具和 MCP 传输层已提供复用基础。接入新 Harness 只需配置或薄适配这一点仍待验证。后续接入时重点观察两处耦合：`HarnessGateway` 同时负责工具 Schema、客户端策略和业务调用；Router 调用 Adapter 的 `_grant` 和 Wiki 的 `_project`。根据实际接入暴露的问题调整边界。

建议用两个真实 Harness 验证同一套契约。对同一知识域搜索同一条已审笔记，读取同一版本，创建草稿，再验证撤权后两边均拒绝读取。检查新增接入的变更是否限于配置或适配层，以及两边的业务和权限行为是否一致。原生 Skill、模型侧延迟加载及 Token 收益按客户端单独实测。此处记录架构判断和建议验证路径。

## 初始配置原则
- 工作区绑定 domain、独立路径、独立 API key/模型账号；不通过提示词自动选择个人/公司库。
- MCP stdio 本地默认；远程 HTTP 需 TLS、鉴权及权限验证，P2。
- 不把所有能力、原始 wiki 和 MCP schema 同时预加载。启动只包含简短规则与 discovery 入口，按需读取。Profiles 是能力过滤，不是 AWR 的 Context Package。
- Harness 不支持动态工具暴露时，记录 recommendation_only；使用静态最小 profile 或 CLI，保留功能但不声称节省初始 schema token。
- 外部模型的上下文发送取决于模型和 Harness；本地 MCP 不意味着离线推理。

## 验收
A03 Claude/Codex 交叉读写合成知识；A08 APM 锁定重复安装/回滚；A12 token 对照；A13 DeepSeek adapter feature matrix；未测不算通过，不因厂商名推断支持。

G0 已实测 SDK→BM stdio，并不等于 Claude/Codex/DSH 接入通过。APM 0.39.1 合成 Skill 目标目录为 `.claude/skills/` 与 `.agents/skills/`；没有 DeepSeek 专用 target 的验证依据，不假定 APM 直接支持它。真实版本、证据和缺口见 [G0 报告](evidence/G0-REPORT.md)。

## KCE-011 模式结论

后续 KCE-011 内部Composer对Codex、Claude和DSH均仅建议模式；这不是声称后三者已接入。没有可启用的native/proxy执行通道，`requested_mode` 只决定返回的请求标记，最终mode始终recommendation_only并附限制。真实G0全量/代理12/3工具发现和1/3次调用证据继续保留，不能将APM安装、Skill发现或MCP list_changed当动态schema认证。未来接入在KCE-012核实版本/公开接口，A12在KCE-014仍须30+固定同模型任务真实usage与质量。当前无新增全局配置或模型调用。见 [KCE-011](evidence/KCE-011.md)。

## KCE-012 受控 stdio 子集

`python -I ABS/scripts/kce-mcp.py --config ABS/deployment.yaml` 组合已有批准、Wiki/Router 与可选 Composer。`deployment.harness.json` 是与配置同名的受保护策略；多个客户端可用同域目录里的不同配置/sidecar，共享同一已审知识根，不修改全局 profile。必须由部署者保护程序、父目录、配置、批准状态和正式区；模型只能通过白名单工具访问，不能获得原始 BM、Vault 或 reviewer 出口。

六工具为 kb_search/read/capture、cap_discover/compose/describe；没有代理执行、审核、发布、撤权、管理或 AWR 工具。模型不可传 domain/reviewer/grant/backend/source SHA。每次调用复核固定 Harness/版本/域、所属域供应商许可、工具白名单和 epoch；返回前再检查策略、来源或知识批准。capture 只接收完整草稿 Markdown，服务生成 inbox 路径，并限制为受信 capture_scope，写入状态不明不自动重试。知识/能力和 MCP 结果均 untrusted_data。

Codex 已有真实合成模型调用；DeepSeek Desktop 0.2.2-rc.3 的公开 probeServer、createMcpToolDefinition 与随附 SDK2.2.0 已实际读写受控网关，包含跨读 Codex 合成 draft 的受信测试批准版本。**这不是 DSH live profile 注册、native/PTC 执行器或模型跨读认证。** 没有读取/迁移真实 profile 或凭据，也没有配置隔离获准的 DeepSeek 模型路由；模型子项 Not tested。Claude 仍按 ADR-019 后置。完整 A03/A13/A14、认证 OS/全出口/云路由和 A12 未验；不能把固定六工具当 lazy 或 Token 节省。实测与复现见 [KCE-012](evidence/KCE-012.md)。

## Gemini CLI 合成域试接

新设备使用 Python 3.12，按照本项目锁定的依赖版本准备 MCP SDK 2.3.0 和 Basic Memory 1.0.0。先准备独立合成域及已就绪的 BM 索引，再将该域的绝对配置路径交给启动器。为 Gemini 单独保存部署配置和同名 `.harness.json`。在策略中使用 `harness: gemini-cli`、本机实际 `harness_version`、`model_provider: google`，仅开放 `kb_search` 和 `kb_read`。`google` 是本次试接选择的供应商标识，须与该合成域 `network.allowed_model_providers` 中的值一致。登录与模型选择由 Gemini CLI 管理。

在项目的 `.gemini/settings.json` 中合并以下配置，并替换三个绝对路径。 [Gemini CLI MCP 配置](https://geminicli.com/docs/tools/mcp-server/)

```json
{
  "mcpServers": {
    "kce": {
      "command": "D:/path/to/python.exe",
      "args": ["-I", "D:/path/to/knowledge-capability-engine/scripts/kce-mcp.py", "--config", "D:/path/to/synthetic/gemini.yaml"],
      "includeTools": ["kb_search", "kb_read"],
      "trust": false
    }
  }
}
```

先在 Gemini CLI 中用 `/mcp list` 检查连接和工具，再用合成查询验证命中、空结果及受限资料拒绝。真实 Gemini 模型与工具调用尚未验收。 [Gemini CLI MCP 检查](https://geminicli.com/docs/cli/tutorials/mcp-setup/)

换设备时，Git 同步源码和 AWR 源台账。评测夹具、原始回执和 Docker 依赖卷须另行转移或复建。KCE-014 仍需正式响应提交、A06 性能复验及 A12 实测。 [验收追踪](21-TRACEABILITY.md)

## Linux 合成验收依赖

Linux 依赖可保存在 Docker 命名卷。执行者使用已核验的卷名运行双域隔离或全量批准脚本，临时容器会将依赖卷只读挂载到 Python 3.13 的 `site-packages`。模型角色不挂载此卷。容器退出后卷继续保留，本机 Python 3.12 开发环境照常使用。

```powershell
$volume = 'kce014-linux-deps-20261212160733'
$python = '.\runtime\py312-mcp\Scripts\python.exe'
docker volume inspect $volume
& $python docs/evidence/kce014_domains_os.py local-volume-check --linux-deps-volume $volume
& $python docs/evidence/kce014_full_authority_host.py --linux-deps-volume $volume
```

上述卷名是本机验收实例。换设备时，按 [Linux 锁定依赖](evidence/G0-linux-requirements.lock)在固定镜像上重建卷，并先验证版本、`pip check`、非 root 断网导入，再使用新卷名。双域脚本每次使用新的阶段名，保留各轮独立报告。

## KCE-010 分发和审计边界

本轮继续固定 APM 0.39.1，使用原生 `install --dry-run`、`install`、`install --frozen`、`install --no-frozen`；只在新合成 scratch 根安装经人工阅读的本地包，独立 APM_HOME/profile，无 compile/force/trust。回滚恢复旧审核源与原生旧锁字节，再由 APM install 恢复生成物，随后 frozen 和 hash 复核。锁 v4 由 APM 实际生成，文件集覆盖 `.agents/skills` 与 `.claude/skills`。手工冲突可提前拒绝并不写锁，不能把无锁当成功。

`audit_apm_deployment` 只认证 local synthetic、0.39.1/v4、Claude/Codex Skill 路径的已审锁 hash、三处原生文件/部署集合、目标/所有权和全部实际文件 hash。其他原生部署分支（local/MCP/LSP/staged/replacements 等）、未知字段或额外资源拒绝，不支持就回退人工复核，不尝试修复/安装。审计必须在受保护静止的部署树进行，不作为真实 Harness 执行代理。

APM 默认帮助路径也可能检查更新；本轮首次帮助输出出现更新提示，未升级。后续使用已核原生 `PROXY_REGISTRY_ONLY=1` 拒绝版本检查/源探测并设置黑洞代理，依赖均本地，无 policy URL。该原生开关不等于完整 OS 网络出口认证，不使用 E2E 开关掩盖行为。完整隔离另用已有固定镜像的非 root、只读挂载、network none 夹具测。

真实 Codex gpt-6.1-sol 两项 no-tools Skill 发现/静态拒绝 smoke 已记录；使用独立 draft 测试副本和独有标记，只认证发现，不将两项 smoke 当全套技能语义测试、A12 或真实执行安全。Claude 目标文件 hash 可复现不等于 Claude 模型已执行，仍按 ADR-019 后置另一设备；完整 A08/G1 未验。详见 [KCE-010](evidence/KCE-010.md)。
