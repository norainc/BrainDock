# BrainDock（KCE Personal）产品理念与架构宣言

> **一句话定位**：BrainDock 是面向个人开发者的**本地优先、跨 Harness 知识与能力工作台**——以纯 Markdown + Git 为权威源，用零依赖派生 FTS5 提供诚实检索，用防注入分层门禁守住规则底线，让大模型在安全围栏内自由组合原子能力。

---

## 一、核心设计哲学：强原子底座 + 模型自由组合 + 薄 Skill 检查单

现代前沿大模型的临场规划与纠错能力已经远超人工写死的僵硬多步工作流。BrainDock 遵循三层分工：

1. **强原子底座（确定性、低延迟、安全兜底）**
   - 向模型暴露极少且正交的原子工具（`kb_search`、`kb_read`、`kb_clue`、`kb_capture`、`cap_discover`、`cap_compose`、`cap_describe`），控制工具面不膨胀。
   - 所有安全底线（秘密拦截、路径防穿越、撤权 `access_epoch` 即时生效、预算截断、`draft-only` 写保护）由底层确定性代码硬卡死，不依赖模型“自觉遵守提示词”。
   - 每个原子工具返回自解释语义（`no_match`、`evidence_required`、`unreviewed_draft`、`reference_only`、`budget_exceeded`），让模型一看即懂下一步该如何组合调用。
2. **模型自由组合（探索自由、临场应变）**
   - 放开只读检索（派生 FTS5 + CJK bigram + `wordness` 消噪 + 一跳关联边 + 分层章节精读）与草稿/线索沉淀的自由组合权，不写死僵硬流程。
3. **薄 Skill 检查单（只在高频易错处兜底）**
   - Skill 保持薄而声明式（20–50 行 Markdown 写明触发条件、推荐原子能力组合、禁区与完成定义），不写成重型黑盒脚本。

---

## 二、Skill 的三层边界与“四问过滤器”

BrainDock 坚决不与 Harness（Codex / Claude Code / Cursor / DeepSeek Harness）争抢通用能力地盘，将 Skill 严格分为三层：

| 层级 | 内容 | 归属 | BrainDock 策略 |
|---|---|---|---|
| **L1 通用编码能力** | 改代码、跑测试、通用 `/plan`、框架调试 | Harness 内置 | **绝不重复造、绝不覆盖** |
| **L2 操作规范种子** | 查证与诚实拒答、L1/L2 沉淀、线索整理成草稿 | BrainDock 自带（3 个极简种子） | 薄而精，保证跨客户端行为一致 |
| **L3 个人专属 SOP** | 个人强偏好、环境禁区、排错/发版检查单 | 用户个人 Capability 库 | 由 `CapabilityComposer` 按任务精选 1–2 个，绝不全量堆进系统提示词 |

**什么样的流程才配成为 Skill？（四问过滤器，至少满足 3 条）**：
1. 过去 1 个月反复教过 AI **≥3 次**的同类流程；
2. 存在**反直觉或强个人偏好**（不约束时大模型按默认习惯大概率做错）；
3. 需要**跨项目、跨 Harness** 携带复用；
4. 有明确的**完成定义（DoD）、验收命令与回滚方法**。

---

## 三、个人分层治理：兼顾“不每次都审”与“防注入篡改”

个人日常高频记录不能要求每写一句就手动批一次，但也不能放任 Agent 在网页剪藏/外部 MCP 注入风险下静默改写核心规则。BrainDock 提供**分层写入 + 两档检索可见性**：

- **L1 线索层（`inbox/notes/YYYY-MM-DD.md`）**：随手备忘、会话摘录与纠偏线索通过 `kb_clue` 直接落盘（强制单行、≤500 字、拦截 7 类秘密形状、禁 frontmatter 注入），**无需人工逐条审批**，且永不污染正式规则页。
- **L2 正式规则/Wiki 层（`wiki/`、`principles/`、`experience/`）**：坚持 `draft-only` 红线；日常攒在 `inbox/*.md`，定期用 `batch-review` 集中看 diff 与 sha256，1 分钟一键批量 `approve / reject / skip`。
- **两档检索可见性开关（`governance_mode`）**：
  - `strict`（默认）：只检索已审正式页，绝对干净；
  - `draft_visible`（个人高频推荐）：正式 `hits` 依然 100% 仅含已审知识，同时独立返回 `draft_hints`（显式标 `trust="unreviewed_draft"`，自动过滤秘密与已拒草稿），实现**“刚记完下个会话立刻能查到，又不破防篡改底线”**。

---

## 四、在 2026 生态中的差异化定位

| 对比维度 | 云端/重型记忆层（Mem0 / Hindsight / Graphiti / OpenViking） | 轻量本地记忆工具（KRouter / QMD / Basic Memory） | **BrainDock（本仓库）** |
|---|---|---|---|
| **写库模型成本** | 高（重度 LLM 事实抽取） | 0 或低 | **0 模型 Token、纯 Python 标准库** |
| **存储与可读性** | 托管库 / 图库 / 服务化虚拟文件系统 | 本地 Markdown | **人机共用 Markdown + Git + 可删可重建 FTS5** |
| **中文检索与拒答** | 依赖英文/通用向量或大模型重排 | KRouter 词法强；QMD 需本地大模型 | **CJK bigram + `wordness` + BM25 + 生字/库外词诚实拒答** |
| **知识 + 能力统一** | 仅 OpenViking 统一，偏重服务化 | 弱或无 | **Wiki 分层预算 + `CapabilityComposer` + APM 锁定** |
| **安全与防注入** | 常规服务权限 | 较弱（可直改规则页或无撤权契约） | **L1/L2 分层 + 秘密拦截 + CAS 审核 + `access_epoch` 即时撤权 + 只读 Hook** |
