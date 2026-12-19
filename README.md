# BrainDock (Knowledge & Capability Engine / KCE)

**带走就能在新电脑 10 秒复活的个人 AI 随身底座 — 本地优先、跨 Harness（Codex / Claude Code / Cursor / DeepSeek）知识与能力工作台。**

> **完整产品理念与生态对比**：见 [PRODUCT-PHILOSOPHY-BRAINDOCK.md](docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md) · **个人单域优先基线**：[ADR-058](docs/19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理)（企业多租户模块 `enterprise/` 与 KCE-018 已冻结归档，保留代码与测试、不阻塞个人版演进）。

## 为什么是 BrainDock？
- **零模型写库、纯本地 Markdown + Git**：零新增第三方依赖的派生 SQLite FTS5（CJK bigram + `wordness` 消噪 + 字段加权 BM25 + 诚实拒答 + 同库轻量关联边），1,000 篇合成笔记热查询 p50 `30.8ms`、Top-1/Recall@5 `20/20`、对抗拒答 `10/10`（[KCE-P01 证据](docs/evidence/KCE-P01.md)）。
- **不用每次都审，也绝不放任篡改**：L1 线索（`kb_clue`）免审落盘 `inbox/notes/`，L2 正式规则坚持 `draft-only` + `batch-review` 一键批量确认；支持 `strict / draft_visible` 两档检索开关（刚记完的线索可立刻带 `unreviewed_draft` 标签查到）。
- **个人 SOP + GitHub 外部 Skill 统一随身带走**：高频重复经验经“四问过滤器（≥3/4）”孵化为个人 Skill 草稿；常用外部 Skill 支持 `reference` 链接映射与 `archived` 本地防删库存档（逐文件 SHA-256 锁定、默认禁执行脚本）。换新电脑拉下个人库，一条 `braindock restore` 离线复活全部检索与技能。
- **强原子底座 + 薄 Skill 种子**：7 个白名单原子工具 + 只读型轻量 Prompt Hook（`scripts/braindock-hook.py`）+ 3 个不与 Harness 抢地盘的声明式种子 Skill（[examples/skills/](examples/skills/)）。

## 个人版快速上手（PowerShell）

```powershell
$env:PYTHONPATH = 'packages'
$env:PYTHONDONTWRITEBYTECODE = '1'
$python = '.\runtime\g0\venv\Scripts\python.exe'

# 1. 在源码仓外的独立目录一键初始化个人工作台（生成配置、权威、FTS5、观测库及 MCP/Hook 片段）
& $python -m kce_core init --dir D:\MyBrainDock --harness codex --governance-mode draft_visible

# 2. 启动受控 MCP 服务（启用派生 FTS5 与 draft_visible 两档可见性）
& $python -I scripts\kce-mcp.py --config D:\MyBrainDock\personal.yaml --derived-fts --governance-mode draft_visible

# 3. 定期一键批量审核 L2 草稿（先 --dry-run 看 diff 与 sha256）
& $python -I scripts\kce-reviewer.py batch-review --config D:\MyBrainDock\personal.yaml --dry-run

# 4. 发现高频重复经验 & 经四问过滤器孵化个人 Skill 草稿
& $python -m kce_core skill candidates --config D:\MyBrainDock\personal.yaml --min-count 3

# 5. 登记外部 GitHub Skill（archived 本地防删库存档 或 reference 链接映射）
& $python -m kce_core skill register --config D:\MyBrainDock\personal.yaml --id my-ext-skill --mode archived --source-url https://github.com/org/repo --ref v1.0.0 --license MIT --local-source D:\path\to\skill

# 6. 换新电脑拉下个人库后，一键离线恢复 FTS5 与已验外部 Skill 存档
& $python -m kce_core restore --config D:\MyBrainDock\personal.yaml --harness codex
```

---

**产品基线 v0.1 · 2026-11-29（2026-12-19 按 ADR-058 切换为个人单域优先基线，当前全量 CI 366 项通过）**

KCE-014仍在实际验收：[进展、失败与缺口](docs/evidence/KCE-014-progress-20261203.md)。2026-12-05，原33任务、1,000条实际批准笔记的三轮真实stdio基准，hot p95为429/431/433ms、full为705/698/710ms，性能及排序子项达标；[99行与主agent重算证据](docs/evidence/KCE-014-performance-verified-20261205.json)保留。当前CI282项结束，281通过、1项跳过；旧性能失败不覆盖。2026-12-06固定CLI0.174的[198单题规则质量评测](docs/evidence/KCE-014-quality-0174-20261206.md)双方三轮均33/33、差0pp；保留1次quota及显式补测，人工质量、真实知识+工具Token和lazy仍未验，完整A06/A12、G1/G2不放行，也不进入KCE-015。

Less Context. Fewer Tools. Better Knowledge.

KCE 是独立于模型与 Harness 的知识与能力优化引擎。它让人和 AI 共用 Markdown 知识，按需发现、选择和使用可复用能力，并根据使用数据优化检索和能力加载。工作状态由 AWR 承担，KCE 不构建 Context Package 或第二套任务系统。

## 如何开始（Codex）
1. 解压到个人电脑的项目目录。目录本身是基础设施工程，不是个人知识库或能力仓库。
2. 用 Codex 打开该目录；若使用已安装的 CLI，可在该目录执行 `git init`（仅在尚无 Git 仓库时）及 `codex`。
3. 先读 [AGENTS.md](AGENTS.md) 与 [CODEX-START.md](CODEX-START.md)，将后者的启动任务交给 Codex。
4. 从 [18-FEASIBILITY.md](docs/18-FEASIBILITY.md) 的 G0 验证开始，不安装未经审核的第三方代码，不直接进入功能开发。
5. 根据真实试验修订规范，记录 ADR，完成 G0 后才开始 P0。

## 基线范围
| 模块 | 角色 | 优先级 |
|---|---|---|
| Obsidian + Basic Memory + Private Git + APM | 基础设施；复用现有能力 | P0 |
| Personal LLM Wiki | 知识预计算与渐进披露 | P0 |
| Knowledge Router | 统一检索、热度加权、按需读取 | P0 |
| Knowledge & Capability Observatory | 轻量事件、热度及质量指标 | P0 |
| Capability Composer | 最小必要能力选择及预算 | P0（按 Harness 能力分级） |
| Knowledge Lineage | 持续记录血缘，每周分析 | P1 |
| Skill Evolution | 每周评估及候选版本，不自动发布 | P1 |
| AWR | 外部工作状态及任务交接，非 KCE 存储 | P0 边界验证；深度接入 P1 |

## 文档阅读顺序
- [00 产品愿景](docs/00-PRODUCT-VISION.md) → [01 PRD](docs/01-PRD.md) → [02 总体架构](docs/02-SYSTEM-ARCHITECTURE.md)
- [03 知识规范](docs/03-KNOWLEDGE-SPEC.md)、[04 能力规范](docs/04-CAPABILITY-SPEC.md)
- [05 Wiki](docs/05-LLM-WIKI-DESIGN.md)、[06 Router](docs/06-KNOWLEDGE-ROUTER.md)、[07 Observatory](docs/07-OBSERVATORY-DESIGN.md)、[08 Composer](docs/08-CAPABILITY-COMPOSER.md)
- [09 Lineage](docs/09-KNOWLEDGE-LINEAGE.md)、[10 Evolution](docs/10-SKILL-EVOLUTION.md)
- [11 Harness](docs/11-HARNESS-INTEGRATION.md)、[12 AWR](docs/12-AWR-INTEGRATION.md)、[13 安全](docs/13-SECURITY-GOVERNANCE.md)
- [14 数据模型](docs/14-DATA-MODEL.md)、[15 API/MCP](docs/15-API-MCP-SPEC.md)
- [16 路线图](docs/16-DEVELOPMENT-ROADMAP.md)、[17 验收](docs/17-ACCEPTANCE-CRITERIA.md)、[18 可行性](docs/18-FEASIBILITY.md)、[19 决策记录](docs/19-ADR.md)
- [20 运维与同步](docs/20-OPERATIONS.md)、[21 追踪矩阵](docs/21-TRACEABILITY.md)

`specs/` 提供 KCE 自定义 JSON Schema；`examples/` 提供合成示例和配置样板。`packages/kce_core` 已有 KCE-004 离线配置与知识校验，`tests/` 有确定性负向测试；`jobs/` 仍为规划入口。所有阈值是待校准设计值；官方文档复核不等于安装或运行验证。

## 本地基础校验

支持 Python 3.12 和 3.13 源码目录运行。使用包含项目固定依赖的隔离环境，并将 `$python` 设为该环境的解释器路径。历史 KCE-014 基准回执记录的是 Python 3.13，3.12 的本机回归记录见 [KCE-014 进展](docs/evidence/KCE-014-progress-20261203.md)。PowerShell 示例：

```powershell
$env:PYTHONPATH = 'packages'
$env:PYTHONDONTWRITEBYTECODE = '1'
$python = '.\runtime\py312-mcp\Scripts\python.exe'
& $python -m kce_core doctor --config examples/deployment.yaml
& $python -m kce_core kb validate --file examples/knowledge-note.md
& $python ci/check.py
```

配置根目录相对配置文件所在目录解析；doctor 只校验，不创建目录或测试外部连接。KCE-004 基础校验本身不承担发布、凭证认证、OS 隔离或模型调用；详见 [KCE-004 证据及限制](docs/evidence/KCE-004.md)。

KCE-005 增加固定 project 的内部 Basic Memory Adapter、受信批准与实际内容一致性检查、inbox 草稿落盘确认及同步后索引协调。当前通过 Python 内部接口集成；尚未开放模型写工具或 `kb capture/read` CLI。运行本轮离线检查：`runtime/g0/venv/Scripts/python.exe docs/evidence/kce005_verify.py`。见 [Adapter 验证与限制](docs/evidence/KCE-005.md)。

## G0 验证进展
KCE-006 增加单域脱敏事件库及基础日/周报告：python -m kce_core report --config PATH --period day --format json（须先由受信程序初始化事件库）。只读报告不创建缺失库、不自动清理；采集/保留/备份为内部 API。见 [事件基础验证](docs/evidence/KCE-006.md)。


2026-11-30：[G0 正式放行矩阵](docs/evidence/G0-GATE-20261130.md)已限定放行 KCE-004 的本地离线合成域基础开发。基础组合、真实 Codex draft 读写、APM Skill 加载及工具/usage 观测已有实测；原生 BM 正式读视图污染失败及受限 gate 复测均保留。**尚非完整产品：真实资料接入、通用授权/审核/撤权、DSH/Claude 模型兼容及效率验收未通过，不宣称 Token 节省或完整 MVP。** [后续任务](docs/evidence/G0-NEXT-TASKS.md)；[历史初轮报告](docs/evidence/G0-REPORT.md)。

## KCE-007 受控审核基础

已增加受控候选、OS 审核身份、版本 CAS、来源依赖与撤回/删除；见 [实测报告及范围](docs/evidence/KCE-007.md)。仅用于合成域开发，实际 Harness 全出口和真实资料接入尚未放行。受信部署程序必须先初始化策略并落实身份/挂载保护；下列示例不自动建库或赋权。

```powershell
$python = 'D:/CodeX/knowledge-capability-engine/runtime/g0/venv/Scripts/python.exe'
$reviewer = 'D:/CodeX/knowledge-capability-engine/scripts/kce-reviewer.py'
# $config 指向已经准备好的合成域绝对配置路径。
& $python -I $reviewer principal --config $config
& $python -I $reviewer list --config $config
& $python -I $reviewer prepare --config $config --draft inbox/proposal.md --target wiki/note.md --expected-revision 0
# 人工查看返回的 candidate_vault，核对 candidate_id、sha256 和来源后再执行：
& $python -I $reviewer approve --config $config --candidate-id $candidateId --candidate-sha $candidateSha
& $python -I $reviewer revoke --config $config --id $assetId --expected-revision 1
```

普通 `python -m kce_core review` 拒绝，模型无 reviewer/role 参数；已撤回内容不得通过原始 Vault 或 BM 接口旁路读取。运行本轮 CI：`runtime/g0/venv/Scripts/python.exe docs/evidence/kce007_verify.py`。既有历史阶段脚本会生成其阶段证据，不应作为当前通用测试入口重复运行。

## KCE-008 Wiki 基础

内部 `WikiService` 已支持经批准的 quick/detail/evidence/full 读取，以及固定来源版本的 capture/distill 草稿组装；无自动模型调用或发布。缺章节可回退同一已审正文；撤权、原文变化和超预算均拒绝。预算是明确标记的保守字节单位，尚不宣称精确 Token 或效率收益。

验证入口：`runtime/g0/venv/Scripts/python.exe docs/evidence/kce008_verify.py`；[范围与实测报告](docs/evidence/KCE-008.md)。本轮未开放新 CLI/MCP，未接入真实资料；下一阶段接 Router 检索。

## KCE-009 Router 基础

内部 `KnowledgeRouter` 使用固定 BM 公开 text 搜索、批准后词项排序、Wiki quick/full 回退及内容字节预算；单域 `HeatService` 从有效事件派生热度，曝光不加热。撤回/来源变化仍通过批准网关立即拒绝，事件故障仅降级观测。没有新全文索引、模型调用或对外 CLI/MCP。

本轮离线验证入口：`runtime/g0/venv/Scripts/python.exe docs/evidence/kce009_verify.py`；[检索评测、真实接口与限制](docs/evidence/KCE-009.md)。检索分数与字节不是模型质量和真实 Token，完整 A05/A06/A07/A12 及部署安全仍需后续验收。

## KCE-011 能力建议与预算

KCE-011 已增加内部 `CapabilityComposer`：C0规则发现、受信实时审批/权限、精确依赖闭包、可选依赖显式加入、计划/正文预算与短时计划失效。当前仅 recommendation_only，无新CLI/MCP或execute；原生lazy和完整A12 Token/质量未验。见 [Composer证据与边界](docs/evidence/KCE-011.md)。

## KCE-012 受控 Harness 接入

新增受信 `python -I scripts/kce-mcp.py --config ABS_CONFIG` stdio 启动器，六工具连接已审知识、draft-only写入和能力建议。真实Codex、DeepSeek安装版公开桥接及独立AWR恢复/不可用降级已做合成实测；Claude与DeepSeek模型、完整A03/A13/A14和生产隔离仍未验。配置、批准与正式区须由受信部署保护，不直接向模型开放BM/Vault或reviewer。见[实际接口与限制](docs/evidence/KCE-012.md)；无native/proxy执行或Token节省声明。

## KCE-013 本地合成冲突与加密恢复

内部组件已实测本地双clone冲突、独立密钥AEAD封存、Git/事件/知识隔离恢复及1,000笔记新索引。旧批准只作审计收据，不自动生效；实际非root Linux身份和模型读钥拒绝已验，CI214项通过。真实第二硬件、Windows多账号、远端服务和长周期灾备仍未认证，G1/G2不放行。见[续验证据与限制](docs/evidence/KCE-013-recovery-final.md)；[初轮部分记录](docs/evidence/KCE-013.md)保留。

## KCE-010 能力目录与合成 APM 分发

内部只读 `build_registry` 从受信固定内容快照编译 C0 目录，依赖精确版本、清单/正文/资源 hash 与权限闭包均校验；当前没有能力执行或发布入口。五份最小 Skill 为 draft，缺产品入口时明确返回未支持。APM 0.39.1 保持唯一安装/锁定工具，KCE 仅审计合成 Skill 生成物；不直接 compile 本项目。

本轮复现：`runtime/g0/venv/Scripts/python.exe docs/evidence/kce010_verify.py`；[实际分发、回滚、Codex 与权限边界](docs/evidence/KCE-010.md)。内容快照不是 Git commit，权限声明不是 OS enforcement；Claude 模型按 ADR-019 后置，完整 A08/G1 尚未放行。
