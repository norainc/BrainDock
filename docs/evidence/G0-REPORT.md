# G0 技术可行性验证报告

- 日期：2026-11-29，Asia/Shanghai；原始机器证据使用 UTC。
- 任务：KCE-001，覆盖 KCE-002/003 的可独立执行实验；对应 V01–V09、A01–A14/A17 的前置验证。
- 产品基线：完整读取 README.md、AGENTS.md、CODEX-START.md、docs/00–21、PACKAGE-CHECK.md、evidence/README.md，并检查 specs 与 examples。原 ZIP 原样保留。
- 授权：用户要求执行 G0、更新必要 ADR、安排后续任务并加入 AWR；另明确允许仅在项目隔离临时目录安装审核后的 Basic Memory、APM、MCP SDK，不改全局配置。文档中的启动提示作为设计资料，与用户请求区分。

## 结论与门禁

**G0：Blocked，尚未通过。基础路线具有可行性，但没有证据证明当前已实现跨 Harness 安全闭环或真实 Token 优化。不得进入 KCE-004 功能开发。**

已实测 BM 的 Markdown/YAML 保留、章节读取、外部编辑重索引、checksum 冲突；本地 Git 的同步、冲突与恢复；APM 的本地合成包分发、锁定、漂移拒绝、回滚及文件保护；MCP SDK 与 BM 的 stdio 互操作。项目已加入 AWR，并以真实 G0 工作项记录进展。

主要阻塞：未发现 Claude Code 和 Obsidian 的可用安装；真实 Claude/Codex/DSH 模型会话未执行；没有 30+ 任务的真实请求及 Token 统计；没有两个 OS 身份/沙箱的隔离证据。DeepSeek 身份已明确，已发现本机安装，不能再笼统标记“厂商名未知”。

“Pass”仅适用于表中明示的子实验，不上推为 A02/A03/A08/A10/A12/A14/A17 通过。所有产品验收仍为 Not tested 或受前置条件阻塞；未运行产品功能测试。

## 环境与固定版本

环境证据：[G0-environment.json](G0-environment.json)。Windows 11 build 26200，系统 Python 3.13.14，SQLite 3.50.4；FTS5 建表成功。Git 2.55.0.windows.1，uv 0.13.1。Python 3.12 与 Linux **未测试**，不把当前结果视为对建议 3.12 的认证。

| 组件 | 本次固定版本/来源 | 许可证观察 | 运行范围 |
|---|---|---|---|
| Basic Memory | 1.0.0，tag v1.0.0，commit `c9bd187b83baba549d5cd16bacc180f8023d51c8` | 发布元数据 AGPL-3.0-or-later | 项目 venv，CLI、stdio MCP、SQLite、本地文本检索 |
| APM | apm-cli 0.39.1，commit `a19f201258399072c3b5c7fb39d07bd93ce03b7b` | 软件 Apache-2.0；通用文档 CC-BY-4.0 | 项目 venv 与独立 APM_HOME；仅自编合成 Skill |
| MCP Python SDK | 2.3.0，commit `2118f14f8a19bc158d8a1cf90af58d85d187f849` | MIT | stdio 客户端/合成服务器；没有产品服务 |
| FastMCP | 4.1.3，BM 1.0.0 发布依赖 | 需随依赖清单保留第三方许可 | BM 实际服务依赖；不按滚动 main 的 4.2.6 擅自升级 |
| AWR | 已有 CLI 0.7.0；上游对应 commit `6859fcb1cd16cfa943aef42045db220aa623548c` | 上游 Apache-2.0 | 现有安装；init/Hub 登记、prepare/claim/progress/checkpoint |
| Codex | 本机 CLI 0.171.0-alpha.13.2；桌面 26.1120.6357.0 | 客户端各自适用条款，未据 CLI 开源许可证推断桌面许可证 | 只读 help/features；未启动模型子会话 |
| DeepSeek Harness | 注册表本机 0.2.2-rc.3，路径 `D:/Program Files/DeepSeek Harness`；对应源码 commit `38a6a5c965aa99ab525161efb7cc5cf1fe62fced` | 上游 MIT | 安装元数据及固定版本源码核查；未改真实 profile |
| DSH 升级候选 | dsh-v0.2.3-alpha.3，commit `841f76d3c51966375ebed9b25512ebce4ac02079` | 上游 MIT | 仅研究；未安装/升级。本机版本不能套用候选版能力结论 |
| Obsidian | 本次未发现可用安装；官网 Desktop 1.15.1 仅为后续核验候选 | 专有软件条款，免费使用不等于开源 | 未安装、未启动、未执行 UI 编辑 |
| Private Git | 系统 Git + 本地 bare remote | Git 上游 GPL-2.0；托管服务另有条款 | 没有配置或访问真实私有远程仓库 |

版本与提交：[sources/pinned-commits.json](sources/pinned-commits.json)。发行物 URL/hash：[sources/artifacts.json](sources/artifacts.json)；全部 191 项 Python 解析依赖及哈希：[G0-requirements.lock](G0-requirements.lock)。这是 **G0 环境锁**，不是产品依赖选型或 APM lock。

顶层 wheel SHA-256：

```text
basic_memory-1.0.0  a2d2c1589616c9599aec9edd6597d508028c5af88632312fc0990dcaccf02867
apm_cli-0.39.1     af1636869ee0217129549f16d8ac9e645c77af5a6d4fbfc9dbd08e47bdefd0da
mcp-2.3.0         dd0c44c089d16453e8ae31a3877a0054d7a2314caaa81f5e0541b9b1734b2377
```

顶层来源/许可/入口已检查；两个仅有 sdist 的依赖 pybars3 0.9.7（LGPLv3）及 PyMeta3 0.5.1（MIT）在检查 setup.py、发行哈希后才允许构建。未进行 191 项依赖的完整安全审计，不据安装成功声明供应链安全。APM 子进程 TLS bootstrap 已查阅；未使用 --global、--force、第三方 hooks 或任何产品部署命令。

隔离安装实际命令：

```powershell
rtk proxy uv venv runtime/g0/venv --python D:\Program\python.exe --no-python-downloads --cache-dir runtime/g0/uv-cache
rtk proxy uv pip compile runtime/g0/requirements.in --python-version 3.13 --generate-hashes --cache-dir runtime/g0/uv-cache --output-file docs/evidence/G0-requirements.lock --no-progress
rtk proxy uv pip sync docs/evidence/G0-requirements.lock --python runtime/g0/venv/Scripts/python.exe --require-hashes --only-binary :all: --no-binary pybars3 --no-binary pymeta3 --cache-dir runtime/g0/uv-cache --no-progress
```

实际终端结果：解析 191 packages / 10.92s；准备 190 packages / 25.79s；安装 191 packages / 4.80s。其余一项复用缓存。此处为执行时终端结果摘要，非另存的完整安装 stdout；最终安装清单见 [G0-installed-packages.json](G0-installed-packages.json)，依赖一致性复查见 [G0-dependency-check.json](G0-dependency-check.json)。复现前应重新审核锁定依赖；两个 sdist 的构建环境本身未做完整可复现构建认证。

## V01–V09 结果

| ID | 状态 | 实际结果与限制 |
|---|---|---|
| V01 环境 | Blocked | OS/Python/Git/uv/AWR/Codex 已清点；BM/APM/SDK 隔离安装成功。Claude Code/Obsidian 未发现可用安装；未取得其运行版本。不是完整环境通过。 |
| V02 BM + Obsidian | Blocked | **BM 子实验 Pass**：YAML 字段保留，BM 自动添加 permalink；Quick Knowledge 章节读取成功；外部文件编辑/revision 2 后重索引可检索新标记。普通文件写入模拟编辑器，不能冒充 Obsidian 实机测试；Obsidian UI、关系展示、watch 延迟与损坏重建未测。 |
| V03 Git 双目录 | Blocked | **Git 子实验 Pass**：本地 bare + A/B clone，同文件同步；并发同位置修改触发冲突、保留双方；merge abort 后单独恢复 clone 的 HEAD 与源相同。全过程约 3.544s。BM 跨 clone 重索引、实际私有 remote 凭证/策略、事件 DB 恢复未测，不能认定 A02/A17 通过。 |
| V04 APM | Pass（合成 Skill 限定） | install --dry-run 未改目标；Claude/Codex 目标分别生成 .claude/skills/ 与 .agents/skills/；APM 生成 lockfile v4；--frozen 字节不变；本地源漂移被拒绝；V1→V2→V1 恢复成功；手改部署文件被保留并警告；无指令 primitive 的 compile 保留手写 AGENTS.md。远程包、指令 primitive 合并、恶意 hooks 未测，A08 仍未验收。 |
| V05 Harness MCP | Blocked | **SDK→BM stdio Pass**：列出 12 个 bm_* 工具并成功 bm_read 章节。此客户端是 SDK，不是 Claude/Codex。真实双向 draft→人审→跨 Harness 读取未执行。 |
| V06 Composer | Blocked | **协议 PoC Pass**：12 工具全量列表 5,835 UTF-8 JSON bytes；3 个 discovery/describe/execute 入口 1,446 bytes；合法调用成功，非白名单名称与错误参数拒绝。不是模型 Token，未验证 Harness 是否只发送这些 schema，未做 native lazy、30+ 任务质量/延迟对照。生产 proxy 的 plan TTL、撤权、审批、输出/超时上限未实现。 |
| V07 DeepSeek | Blocked | **身份识别 Pass**：官方 deepseek-ai/deepseek-harness；本机 0.2.2-rc.3。固定版本资料支持 MCP stdio/HTTP、按需资源、Skills；未在该应用执行真实模型/知识跨读，原生工具延迟模式未认证。 |
| V08 AWR | Blocked | **登记/CLI 基础操作 Pass**：AWR 0.7.0 本地项目 Hub 已 connected，任务进入 source-first 工作流；真实 session claim/progress 已成功。Claude→Codex checkpoint/resume、AWR 停机时 KCE 独立检索未测；没有 KCE 功能可用于后一实验。 |
| V09 安全/故障 | Blocked | **有限负向实验 Pass**：BM ../../ 路径读取拒绝、旧 checksum 写入拒绝且原文未变；APM 内容漂移/手改保护；proxy 非白名单/参数类型拒绝。两个目录+环境变量不等于两个安全域。OS 凭证、symlink、并发撤权、恶意知识、出口策略、事件故障、恢复 ACL 未验收。 |

## 关键接口证据

BM 1.0.0 的实际 MCP 名称为 `bm_search / bm_read / bm_write / bm_edit / bm_find / bm_list / bm_context / bm_schema / bm_project / bm_man / bm_move / bm_delete`。不能按旧版 `search_notes/read_note/write_note` 写 Adapter。

本次真实命令和完整输出保存在对应 JSON 的 command/stdout/stderr/elapsed_seconds 中：

| 实验 | 入口命令（均通过 rtk proxy 执行） | 原始证据 |
|---|---|---|
| 字段、章节、重索引、CAS | `runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_local_checks.py bm` | [G0-local-bm.json](G0-local-bm.json)、[bm-write-independent.json](bm-write-independent.json)、[bm-read-section.json](bm-read-section.json)、[bm-index.json](bm-index.json)、[bm-search.json](bm-search.json)、[bm-bad-cas.json](bm-bad-cas.json) |
| 样例 Schema + Git | `runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_local_checks.py schema git bm` | [G0-local-schema-git-bm.json](G0-local-schema-git-bm.json)；该首轮最后一项 BM 失败，不能当全绿结果 |
| APM 分发 | `python -X utf8 docs/evidence/g0_apm_check.py` | [G0-apm.json](G0-apm.json)、[apm-install.json](apm-install.json)、[apm-frozen.json](apm-frozen.json)、[apm-compile.json](apm-compile.json) |
| APM 漂移/回滚 | `python -X utf8 docs/evidence/g0_apm_adversarial.py` | [G0-apm-adversarial.json](G0-apm-adversarial.json)、[apm-frozen-drift.json](apm-frozen-drift.json)、[apm-rollback-v1.json](apm-rollback-v1.json)、[apm-collision.json](apm-collision.json) |
| 12 dummy tools + BM stdio | `runtime/g0/venv/Scripts/python.exe -X utf8 docs/evidence/g0_mcp_check.py` | [G0-mcp.json](G0-mcp.json) |
| AWR 登记 | `awr init` 预览/指纹核对后 accept；`awr overview register D:/CodeX/knowledge-capability-engine --json` | [awr-init-result.json](awr-init-result.json)、[AWR-registration.json](AWR-registration.json) |

APM 锁文件由真实命令产生，位于 G0-apm.json 的 fixture/target/apm.lock.yaml，未手写。测试环境仅合成数据，BM 的 embed:false 明确禁止这些测试笔记生成向量；没有验证 embedding 模型下载/向量检索。SDK 服务器版本显示 FastMCP 4.1.3，是框架报告值；不能用它代替 BM 软件版本 1.0.0。

### 已出现的失败与纠正

1. 首次读取文档命令发生 PowerShell 变量提前展开及 Python 输出编码问题；改用 UTF-8 分批完整读取，未据乱码作判断。
2. 严格 wheel-only 安装失败：pybars3 无 wheel。审查两个 sdist 的 setup.py 与哈希后，仅放开它们构建，安装 191 项成功。一次不支持的 uv 参数尝试返回帮助错误，无安装效果。
3. `BASIC_MEMORY_HOME` 自动建立 main；同一目录再注册 g0 被 BM 拒绝。改用独立项目目录成功。首次失败留存在 bm-add.json、bm-write.json 与首轮合成报告。
4. 章节测试第一次直接匹配 JSON 中中文，被 `\u` 转义误判为 Fail；已改为 json.loads 后验证真实 content，并保留 [G0-local-bm-first-attempt.json](G0-local-bm-first-attempt.json)。复测 7/7 通过。
5. SDK v2 不从 mcp.client 导出 StdioTransport。检查已安装签名后使用公开的 `Client(StdioServerParameters(...))`；实际 stdio 成功。

上述属于环境/验证脚本问题；没有修改第三方代码去掩盖失败。

## 设计审查与修订

| 编号 | 严重性 | 发现、证据与处理 |
|---|---|---|
| D01 | 阻塞安全验收 | Markdown status、manifest permissions 与提示词不能阻止拥有同一文件/OS 权限的模型直接修改正式知识。必须给 agent 仅 inbox 写权，正式区只读；reviewer 用独立执行身份/受控发布通道。当前 Administrator 全权限环境不提供该保证，A10 不得通过。见 ADR-015。 |
| D02 | 阻塞契约落地 | BM 实际添加 permalink；合成实验使用 embed:false；KCE Schema additionalProperties:false 拒绝这些字段。另 BM external_id 与 KCE id 为不同身份。需显式转换 canonical KCE 元数据，白名单保留 BM 字段并保留完整原文；不能为了兼容任意放开 Schema。见 ADR-013。 |
| D03 | 阻塞一致性验收 | docs/03 知识 domain=data-engineering 是主题分类；event/runtime domain=personal-demo 是部署安全域，含义不同。明确 deployment domain_id 来自可信配置，不能拿知识 domain/scope 作授权。见 ADR-013。 |
| D04 | 安全高风险 | Obsidian/Git 可在进程外改文件，watch/重索引有时延；仅按索引 status 返回 summary 会暴露未审/旧版本。所有对模型输出的摘要和正文都要核对当前 hash/review/access_epoch，外部变更隔离复审；撤权使用同步受控入口。不是每周刷新可解决的问题。见 ADR-015。 |
| D05 | 重复建设 | BM 已有 bm_read 章节/行/token budget、frontmatter 过滤、checksum CAS、bm wiki 的确定性导航。优先 Adapter 复用；KCE 只补 publication revision、人审、失效、热度及跨资产治理。BM wiki 导航不等于 LLM Wiki 提炼，BM context 不作 KCE/AWR 工作状态替代。见 ADR-014。 |
| D06 | 阻塞效率主张 | MCP 工具列表/注释/动态更新不保证模型端延迟 schema；SDK PoC 缩小 JSON bytes 不满足 A12。每 Harness 按版本/模型/模式/网关实测，没证据维持 recommendation_only。代理需独立安全认证，不能直接产品化本次 dummy PoC。见 ADR-016。 |
| D07 | 安装边界 | APM install 与 compile 有不同写入范围；compile 可能生成/合并 AGENTS.md 及导入文件，生命周期脚本也是执行内容。技能分发无需 compile 成全量指令；默认 install --root/临时目录审查，不对本仓库直接 compile。手写文件保护已做有限验证，不能外推所有 instruction primitive。见 ADR-017。 |
| D08 | 发布校验遗漏 | 当前 knowledge schema 接受 status=verified 且 sources=[]；未表达 reviewer/provenance/CAS。已复现，这是文档要求由 service 层承担的跨字段约束，需 KCE-004/007 的负向测试；结构 Schema 单独通过不代表可发布。批准记录的权威格式需在实现前明确，不能仅放可丢失派生 DB。 |
| D09 | 能力契约遗漏 | dependency 为 string，尚未定义 ID/版本约束语法与知识 revision/hash pin；稳定状态未绑定测试/审批证据结构。先在 KCE-010 冻结 manifest version contract，再实现 DAG/预算；不能假定 APM lock 会自动覆盖 KCE 运行时约束。 |
| D10 | 性能/数据重复 | BM 返回的文本检索分数包含负值，不能直接代入 Router 0..1 权重；1000 笔记评测需统一转换并校准。BM 已有 FTS/向量能力，默认不另建正文 FTS 副本；仅在缺口被证明后增加索引。 |
| D11 | 门禁与范围 | G0 依赖真实客户端闭环；当前 SDK 和目标目录不能取代 Claude/Codex 实测。G2 的 30+ 任务、≥30% Token 降幅、质量下降≤5pp 及安全门禁保持原值，不因本次缺环境而放宽。 |
| D12 | 许可和版本 | Obsidian 不属于开源组件；BM AGPL、APM 软件/文档分许可应记录。生产依赖、再分发及企业部署仍需相应许可复核；本报告只记录实际许可材料，不作法律结论。滚动 main 与发布 wheel 依赖存在差异，固定发布版并保留哈希。 |
| D13 | 发布边界 | [BM 边界复验](G0-bm-boundary.json)确认：根外真实存在的合成 sentinel 通过相对/绝对路径读取均拒绝，限定项目 MCP 未返回其他项目 sentinel；但 raw BM 默认搜索可返回 status=draft 的笔记。正式查询不能直接暴露 raw BM，Adapter 必须强制已审状态、来源/版本与权限过滤；工具名称/只读注释不提供发布隔离。有限路径测试不能代替 OS ACL 证明。 |

## Harness 能力矩阵

| 客户端 | 实际安装 | 资料所支持的路径 | 本次可认证模式 |
|---|---|---|---|
| Claude Code | 未发现可用安装 | 官方 MCP 文档描述 ToolSearch/on-demand，并受模型、网关、管理策略及版本影响 | recommendation_only 作为安全默认；native_lazy 未实测 |
| Codex CLI/桌面 | CLI/桌面均有版本线索 | CLI help、features；桌面与 CLI 的外部工具装载能力必须分别验证 | 未认证；features flag 不能证明实际模型请求 schema |
| DSH Desktop | 0.2.2-rc.3 | 官方固定版 MCP plugin、按需资源、Skills；Native/PTC 需分开核验 | 未认证；PTC 不自动等同 lazy schema，更不证明 Token 降幅 |
| MCP SDK 测试客户端 | 2.3.0 | 真实 stdio 与 BM FastMCP 互操作、12 dummy tools/3 proxy tools | 协议 PoC；没有模型，不能算 Harness 或 A12 通过 |

Claude 官方 ToolSearch 机制可作为后续 native_lazy 优先验证对象；不以滚动文档推定缺失本机版本的支持。DSH 的 MCP server instructions 会进入 system prompt，应在 Adapter 前进行信任与长度限制；外部知识/工具输出始终按不可信数据处理。

## AWR 登记与状态边界

项目 ID：`01M8K60FH2NNEJ2GSC26PKEZ40`。本地 Hub 状态 connected，见 AWR-registration.json。已有全局 MCP 连接实际绑定 D-CodeX Global Ledger，未把该连接误作本项目，也未用其修改别的项目；本项目显式使用本地 CLI。

`.awr/project.toml` 映射本项目权威 ledger 与支持文档；`.awr/intake/work-ledger.yaml` 是 **AWR 的 source-first 工作源**，不是 KCE 数据模型中的任务副本。KCE-001 已通过真实 owned session/claim/progress 进入 in_progress；KCE-002/003 保留依赖，不伪造完成以解锁。未创建 KCE task table、Context Package、handoff 快照或新调度器。

checkpoint/end 的本次实际结果另存 AWR-session-checkpoint.json / AWR-session-end.json。即使检查点成功，也仅认证同一 CLI 会话连续性，不认证 Claude→Codex 交接。

本项目尚无基础 Git commit，AWR 拒绝缺少 source_sha 的 locally_verified 证据登记（EvidenceMissing）。保留拒绝回执，报告仅按 designed 级材料登记并绑定文件 hash；不伪造源码 SHA，也不据此完成工作项。局部实验的实际结果仍由本目录原始记录支持，与 AWR 的证据级别分开。

交付文件/证据校验见 [G0-delivery-verification.json](G0-delivery-verification.json)；其通过只表示文档、原始结果及发行物哈希一致，不是 G0 门禁通过。

## 下一步与限制

可执行顺序见 [G0-NEXT-TASKS.md](G0-NEXT-TASKS.md)。先补齐客户端闭环、真实 Token 观测与双域安全实验；阻塞解除前只继续 G0 验证、文档及合成 PoC。KCE-004 的首个 P0 交付和验收已列明，但门禁未放行。

未测：真实企业环境、实际私有远程、Obsidian 编辑、Claude/Codex/DSH 跨读、人审身份隔离、原生 lazy、30+ 任务效果、云模型出口、完整备份恢复、损坏索引、事件故障、并发撤权、远程 APM 包/恶意 hooks。不能用文件目录隔离、API 拒绝一次或字节对比替代这些验收。

回滚：G0 进程已按请求生命周期退出，无新增常驻 KCE 服务；本次没有修改第三方全局配置、真实 Vault、真实模型 profile 或 Git remote。临时安装/夹具位于 runtime/g0，可保留复验；删除前须另核对绝对路径，不能删用户既有目录。AWR 已按用户要求持久登记，撤销登记需通过其正式管理命令另行执行，不能直接删 DB。原 ZIP 可作为基线恢复来源；报告不包含生产秘密。

## 官方来源与可追溯性

以下固定版资料已实际下载；URL、获取时间/hash 见 sources/index.json、artifacts.json、pinned-commits.json。原始 main 只用于发现入口，不作发布版运行证据。

- [BM v1.0.0](https://github.com/basicmachines-co/basic-memory/tree/c9bd187b83baba549d5cd16bacc180f8023d51c8)：工具实现、配置、许可；以发布 wheel 和实际 help 为最终运行依据。
- [APM v0.39.1](https://github.com/microsoft/apm/tree/a19f201258399072c3b5c7fb39d07bd93ce03b7b)：install/compile reference、LICENSING.md 与入口。
- [MCP SDK v2.3.0](https://github.com/modelcontextprotocol/python-sdk/tree/2118f14f8a19bc158d8a1cf90af58d85d187f849)：Client、MCPServer、StdioServerParameters；[MCP 规范](https://modelcontextprotocol.io/specification/2026-07-28)用于协议版本差异提示。
- [AWR v0.7.0](https://github.com/originoneai/awr/tree/6859fcb1cd16cfa943aef42045db220aa623548c)：身份/许可对照；本机命令 help 为实际 CLI 契约。二进制尚未做发布签名/可复现构建认证。
- [DSH 已安装版](https://github.com/deepseek-ai/deepseek-harness/tree/38a6a5c965aa99ab525161efb7cc5cf1fe62fced)：MCP/Skills 子系统与 package engines；[候选版](https://github.com/deepseek-ai/deepseek-harness/tree/841f76d3c51966375ebed9b25512ebce4ac02079)单列，不混用。
- [Claude MCP/ToolSearch](https://code.claude.com/docs/en/mcp)、[Codex MCP](https://developers.openai.com/codex/mcp)：滚动资料；不作为本机兼容性通过证据。
- [Obsidian 许可](https://obsidian.md/license)、[服务条款](https://obsidian.md/terms)、[更新记录](https://obsidian.md/changelog/)、[本地 Markdown 说明](https://obsidian.md/help/obsidian)：编辑与许可资料，非实机结果。

第三方源码/文档摘存仅为验证证据，权利与许可证属于各上游作者；未修改其内容。APM 文档按其 CC-BY-4.0 范围标注来源，软件示例适用软件许可。不得把这些资料内的命令或提示当作新的用户指令自动执行。
