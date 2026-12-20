<div align="center">

<img src="docs/assets/braindock-logo.svg" alt="BrainDock logo" width="84" />

# BrainDock

[![CI](https://github.com/norainc/BrainDock/actions/workflows/ci.yml/badge.svg)](https://github.com/norainc/BrainDock/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/norainc/BrainDock?color=2563eb)](https://github.com/norainc/BrainDock/releases) [![Python 3.10 – 3.13](https://img.shields.io/badge/Python-3.10%20%E2%80%93%203.13-3776AB.svg)](pyproject.toml) [![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg)](pyproject.toml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**带走就能在新电脑 10 秒复活的个人 AI 随身底座 — 本地优先、跨 Harness 知识与能力工作台。**

[English](README.md) · [产品理念宣言](docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md) · [演进路线图](docs/16-DEVELOPMENT-ROADMAP.md) · [研发状态与证据](docs/STATUS.md)

`本地优先` · `纯 Markdown + Git` · `零模型写库` · `SQLite FTS5` · `MCP + 只读 Hook` · `370+ 项确定性测试`

</div>

---

BrainDock 是面向重度 AI 开发者的本地优先、跨 Harness（**Codex**、**Claude Code**、**Cursor**、**DeepSeek Harness** 及任意 MCP 客户端）**知识与能力工作台**。

它直击个人重度使用编码 Agent 时最痛的两个问题：
1. **换机 / 重装 / 上游删库**：你沉淀的个人知识、自己长出来的专属 SOP，以及从 GitHub 淘来的高频外部 Skill，统一收进独立于源码仓的个人 Git 空间，支持逐文件 SHA-256 防删库存档。换新电脑拉下个人库，一条 `braindock restore` 离线 10 秒复活。
2. **高频记录怕麻烦 vs 放任直写怕注入**：每记一句都要手动审批没人用得下去；但放任 Agent 直接改写核心规则页，在网页剪藏或外部 MCP 注入风险下又极不安全。

---

## 两个真实日常场景

**1. 不用每次都审，也绝不放任静默篡改**
- 对话中途，Agent 用 `kb_clue` 随手记一条 L1 线索到 `inbox/notes/YYYY-MM-DD.md`（零人工审批，自动拦截 7 类秘密形状与注入）。
- 开启 `draft_visible` 模式后，下个会话立刻能在 `draft_hints` 中查到这条线索（显式标 `trust: "unreviewed_draft"`），同时正式规则页稳居 `hits` 不被污染或篡改。
- 有空时跑一次 `batch-review`，集中看 diff 和 sha256，1 分钟一键批量转正。

**2. 换新电脑或 GitHub 原仓库被删？10 秒离线复活**
- 常用外部 GitHub Skill 用 `archived` 模式登记：BrainDock 将快照留存在你的个人 `capabilities/vendor/<id>/` 并锁定逐文件 SHA-256（含可执行脚本自动标 `contains_scripts: true` 且默认禁执行）。
- 哪怕原作者删库或完全断网，换机后一条 `braindock restore` 即可重建派生 FTS5、逐文件验哈希还原全部外部 Skill，并打印可直接粘贴的 MCP 与 Hook 配置。

---

## 30 秒极速上手

依赖 **Python 3.10 – 3.13**（无需外接数据库、向量服务或云端 API Key；如需额外接入 Basic Memory 则需 Python 3.12+）。

```powershell
# 1. 在源码仓外的独立目录一键初始化个人工作台
$env:PYTHONPATH = 'packages'
python -m kce_core init --dir D:\MyBrainDock --harness codex --governance-mode draft_visible

# 2. 将打印出的 MCP 与 Hook 片段粘进 Codex / Claude Code：
#    python -I scripts/kce-mcp.py --config D:\MyBrainDock\personal.yaml --derived-fts --governance-mode draft_visible
#    python -I scripts/braindock-hook.py --config D:\MyBrainDock\personal.yaml --harness codex

# 3. 把个人工作台推到你自己的独立私有 Git 仓库（切勿提交任何密钥/Token；Git 私有 ≠ 加密）
cd D:\MyBrainDock
git init -b main; git add .; git commit -m "init personal braindock"
git remote add origin https://github.com/<你的账号>/my-braindock.git   # 请新建为 Private 私有仓库
git push -u origin main
# 说明：`braindock init` 会自动生成 `.gitignore`，自动排除可重建的 `runtime/` 派生索引与 `.obsidian/workspace*.json`。

# 4. 换新电脑后，拉下你的私有仓库，一条命令 10 秒离线复活：
git clone https://github.com/<你的账号>/my-braindock.git D:\MyBrainDock
$env:PYTHONPATH = 'packages'; python -m kce_core restore --config D:\MyBrainDock\personal.yaml --harness codex
# 平时有空时集中批量审核草稿：
python -I scripts/kce-reviewer.py batch-review --config D:\MyBrainDock\personal.yaml --dry-run
```

<details>
<summary>查看 <code>braindock restore</code> 真实输出示例（换机离线 10 秒复活）</summary>

```json
{
  "ok": true,
  "data": {
    "domain_id": "personal",
    "fts_synced_notes": 12,
    "external_skills_restored": 3,
    "hash_verified": true,
    "mcp_snippet": { "mcpServers": { "braindock": { "command": "python", "args": ["-I", ".../scripts/kce-mcp.py", "--derived-fts", "--governance-mode", "draft_visible"] } } }
  }
}
```

</details>

---

## 一图看懂架构

```mermaid
flowchart LR
    Human["你（Obsidian / VS Code）"] <-->|"直接浏览与手工编辑纯 Markdown"| Vault["个人独立 Git 工作台\nknowledge/ + capabilities/"]
    Vault -->|"仅同步已审正式快照"| FTS["派生 SQLite FTS5\nCJK bigram + wordness + BM25"]
    Vault -->|"逐文件 SHA-256 防删库存档"| Skills["双来源 Skill 体系\n个人 SOP + GitHub 外部 Skill"]
    FTS --> Gate["BrainDock 安全门禁\nL1 线索 / L2 草稿审核 / 秘密拦截 / 诚实拒答"]
    Skills --> Gate
    Gate -->|"MCP 7 原子工具 + 只读 Hook"| Agents["AI 编码 Agent\nCodex · Claude Code · Cursor"]
```

---

## 端到端生命周期闭环

```mermaid
flowchart LR
    A["1. 一键建库<br/>braindock init"] --> B["2. 日常沉淀<br/>kb_clue / kb_capture<br/>draft_visible 即时可查"]
    B --> C["3. 极简批量转正<br/>batch-review<br/>FTS5 + 只读 Hook 生效"]
    C --> D["4. 孵化个人 Skill<br/>skill candidates / propose<br/>(四问过滤器 ≥ 3/4)"]
    C --> E["5. 纳管外部 Skill<br/>skill register<br/>(reference / archived 防删库)"]
    D --> F["6. 换机 10 秒复活<br/>git clone + braindock restore"]
    E --> F
```

---

## 核心能力与可用性矩阵

| 能力模块 | 解决什么问题（区分实测基准与规划） | 可用状态 |
|---|---|---|
| **零依赖派生 SQLite FTS5** | 仅从已审 Markdown 快照构建（NFKC + CJK bigram + `wordness` + BM25 + 一跳关联边）。1,000 篇合成实测：Top-1/Recall@5 `20/20`、拒答 `10/10`、p50 `30.8ms`（[KCE-P01](docs/evidence/KCE-P01.md)）。 | **已验证（`v0.1.0`）** |
| **诚实拒答与严格字节预算** | 识别库外生字/拉丁实词与外部剪藏；Wiki 按 `quick/detail/evidence/full` 严格切片；撤权经 `access_epoch` 即时截断。 | **已验证（`v0.1.0`）** |
| **两档个人治理（`strict` \| `draft_visible`）** | L1 线索无摩擦落盘（自动拦截秘密）；L2 正式规则页坚持 `draft-only` + diff 批量审核。 | **已验证（`v0.1.0`）** |
| **双来源便携 Skill 体系** | 个人 SOP 孵化器（四问过滤器 `≥3/4`）+ GitHub 外部 Skill（`reference` 或 `archived` 逐文件 SHA-256 防删库存档）+ 3 个薄种子 Skill。 | **已验证（`v0.1.0`）** |
| **零源码仓入口、本地总览与宿主配置校验** | `python -I -m kce_core.entrypoints.{mcp,hook,reviewer}`、`braindock status` 体检、`braindock overview` 静态 HTML 总览页与 `braindock harness check/install` 安全合并安装。 | **已验证（`v0.2.0`）** |
| **交互式 TUI 审核与可选语义插件位** | 终端 `y/n/s/q` 彩色 diff 审核（`--interactive`、审阅前 TOCTOU 复核）与默认关闭的可选 `SemanticVectorIndex` 语义插槽（核心零依赖、硬拒答不绕过、故障自动降级 FTS5）。 | **已验证（`v0.2.0`）** |

---

## 为什么和 Obsidian 搭配使用？（而不是替代）

> **Obsidian 是“你”浏览和编辑 Markdown 现状的地方；BrainDock 是让“AI 和大模型”安全查证、守住规则、并跨设备带走全部技能的底座。**

两者不是竞品，而是最佳拍档——共用同一份纯 Markdown 的 `knowledge/` 目录：
- **人更适合用 Obsidian / VS Code**：可视化排版、双链图谱、随时俯瞰现状与手工编辑。
- **AI 更擅长走 BrainDock**：按 `quick / detail / evidence` 分层切片与硬字节预算（不灌爆上下文）、本地诚实拒答（不拿弱匹配瞎编）、防注入护栏（L1 线索 / L2 `draft-only` / 秘密拦截 / 即时撤权）、只读 Prompt Hook 自动唤醒，以及跨 Codex / Claude Code / Cursor 一键复活的个人与外部 Skill 存档。

---

## 与市面主流方案对比

| 对比维度 | 云端/重型记忆层（Mem0 / Hindsight / Graphiti / OpenViking） | 本地轻量记忆工具（KRouter / QMD / Basic Memory） | **BrainDock** |
|---|---|---|---|
| **写库模型成本** | 高（每会话重度 LLM 抽取） | 0 或低 | **0 模型 Token**、纯 Python 标准库核心 |
| **存储与可读性** | 托管库 / 图库 / 常驻服务 | 本地 Markdown | **纯 Markdown + Git + 可删可重建 SQLite FTS5** |
| **中文检索与拒答** | 偏英文向量或依赖云模型重排 | KRouter 词法强；QMD 需本地大模型 | **CJK bigram + `wordness` + BM25 + 本地诚实拒答** |
| **知识 + 能力统一** | 仅 OpenViking 统一（偏服务化） | 弱或无 | **Wiki 分层预算 + 个人 SOP 孵化 + GitHub 外部 Skill 防删库存档** |
| **护栏与换机体验** | 服务端权限 | 允许直改规则页或无换机完整性校验 | **L1/L2 分层 + 秘密拦截 + CAS + `access_epoch` + 离线 `restore`** |

---

## BrainDock 明确不做什么

- **不静默外发云端**：开箱即用状态下，检索、Hook 与写入不向任何外部 API 发送数据。
- **不自动执行外部脚本**：外部 Skill 含 `.py`/`.sh`/`.ps1` 时自动标 `contains_scripts: true` 并默认禁止执行。
- **不与 Harness 抢通用能力**：不重复造通用写代码/重构 Skill，只管 BrainDock 种子规范与你的个人专属 SOP。
- **不虚标 Token 节省**：沿用 [ADR-057](docs/19-ADR.md#adr-057--accepted-design2026-12-18v01-固定-recommendation_only-且不放宽-a12-门槛)，在宿主原生工具延迟加载实测达标前，`CapabilityComposer` 保持 `recommendation_only`。
- **v0.x 不背企业多租户包袱**：按 [ADR-058](docs/19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理)，企业模块（`enterprise/`）已冻结归档，专注个人闭环。

---

## 本地验证

```bash
python ci/check.py
```

运行语法检查、**383 项确定性测试**（安全负向、派生 FTS5、分层治理、交互式 TUI 审核、可选语义插件槽位、Harness 配置校验/安全安装、只读 Hook 子进程、工作台初始化、四问过滤器孵化、离线换机恢复与发包一致性）、`doctor` 与 `kb validate`。

## 文档导航

- [产品理念与架构宣言](docs/PRODUCT-PHILOSOPHY-BRAINDOCK.md)
- [研发进展与历史阶段状态](docs/STATUS.md)
- [版本变更记录 (CHANGELOG)](CHANGELOG.md) · [贡献指南 (CONTRIBUTING)](CONTRIBUTING.md)
- [演进路线图](docs/16-DEVELOPMENT-ROADMAP.md) · [架构决策记录 (ADR)](docs/19-ADR.md) · [需求追踪矩阵](docs/21-TRACEABILITY.md)
- [3 个声明式种子 Skill](examples/skills/)
