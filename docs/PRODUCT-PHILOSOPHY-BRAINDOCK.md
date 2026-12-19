# BrainDock 产品理念与架构宣言

> **一句话定位**：**带走就能在新电脑 10 秒复活的个人 AI 随身底座**——面向重度 AI 开发者的本地优先、跨 Harness（Codex / Claude Code / Cursor / DeepSeek Harness）知识与能力工作台。
>
> 以纯 Markdown + Git 为权威源，用零依赖派生 SQLite FTS5 提供诚实检索，用防注入分层门禁守住规则底线，把“自己沉淀的知识与个人 SOP”和“从 GitHub 淘来的高频外部 Skill”统一纳管，让大模型在安全围栏内自由组合原子能力。

---

## 一、我们要解决的四个真实痛点

1. **记忆断层与幻觉**：今天在 Claude Code 里定好的架构规范、踩过的坑，明天换到 Codex 或新会话就忘了；普通向量检索遇到库外问题容易强行拼凑、胡乱引用。
2. **个人日常“太重用不起来” vs “太松怕被注入篡改”**：每记一句话都要手动审批没人用得下去；但放任 Agent 直接改写正式规则页，在网页剪藏或外部 MCP 注入风险下又极不安全。
3. **重度 AI 开发者最痛的“换机 / 上游删库”问题**：平时攒了一堆好用的知识与从 GitHub 淘来的 Skill，一换电脑或重装系统就得重新翻收藏夹一个个装，甚至遇到原作者删库、改名或断网直接失联。
4. **工具与 Skill 膨胀**：无脑往提示词里塞几十个通用 Skill 和上百个工具 schema，既撑爆上下文，又拉低模型选择准确率。

---

## 二、核心设计哲学：强原子底座 + 模型自由组合 + 薄 Skill 检查单

前沿大模型的临场规划与纠错能力已经远超人工写死的僵硬多步工作流。BrainDock 遵循清晰的三层分工：

1. **强原子底座（确定性、低延迟、安全兜底）**
   - 向模型暴露极少且正交的 7 个白名单原子工具（`kb_search`、`kb_read`、`kb_clue`、`kb_capture`、`cap_discover`、`cap_compose`、`cap_describe`），严控工具面不膨胀。
   - 所有安全底线（7 类秘密拦截、路径防穿越、撤权 `access_epoch` 即时生效、UTF-8 字节预算、`draft-only` 写保护）由底层确定性代码硬卡死，不指望模型“自觉遵守提示词”。
   - 每个原子工具返回自解释语义（`no_match`、`evidence_required`、`unreviewed_draft`、`reference_only`、`budget_exceeded`），让模型一看即懂下一步该如何自主组合。
2. **模型自由组合（探索自由、临场应变）**
   - 放开只读检索（派生 FTS5 + CJK bigram + `wordness` 消噪 + 一跳关联边 + Wiki 分层精读）与草稿/线索沉淀的自由组合权，不写死僵硬流程。
3. **薄 Skill 检查单（只在高频易错处兜底）**
   - Skill 保持薄而声明式（几十行 Markdown 写明触发条件、推荐原子能力组合、禁区、验收标准与回滚方法），不写成重型黑盒脚本。

---

## 三、双来源个人 Skill 体系：自己长出来的 SOP + GitHub 淘来的外部 Skill

个人常用的 Skill 本来就分两类，BrainDock 将它们**统一纳入个人 `capabilities/` 仓库管理**（与 BrainDock 源码仓物理隔离，`git pull` 升级程序绝不覆盖你的个人资产）：

### 1. 自己长出来的个人专属 SOP（三层边界 + 四问过滤器）
BrainDock 不与 Harness 抢通用能力地盘：
- **L1 通用编码能力**（改代码、跑测试、通用 `/plan`）→ 完全交给 Harness 内置，**绝不重复造**；
- **L2 BrainDock 自身种子 Skill**（`braindock-recall` / `braindock-capture` / `braindock-distill`）→ 3 个极简操作规范，保证跨客户端行为一致；
- **L3 个人专属 SOP** → 从日常高频重复的知识与线索中自然生长，必须通过 **“四问过滤器”（至少满足 3/4 项，否则留在普通 Wiki 笔记即可）**：
  1. **高频重复**：过去 1 个月反复教过 AI **≥3 次**的同类操作；
  2. **反直觉 / 强个人偏好**：不约束时大模型按默认习惯大概率做错；
  3. **跨项目、跨 Harness 复用**：换工具或开新仓库依然想带着走；
  4. **有明确完成定义（DoD）与验收动作**：说得清跑什么验证、失败怎么回滚。

### 2. 从 GitHub 淘来的高频外部 Skill（双模映射 + 防删库存档）
通过 `capabilities/external-skills.json` 统一登记外部来源、固定版本（commit/tag）与开源许可证，支持两种模式：
- **`reference`（链接映射）**：轻量记录上游 URL、固定版本与 SHA-256；
- **`archived`（本地防删库存档，推荐）**：将已审核的外部 Skill 快照直接留存在 `capabilities/vendor/<id>/`（随你的个人 Git 同步），逐文件锁定 SHA-256；若含可执行脚本自动标 `contains_scripts=true` 且**默认禁止自动执行**。
- **换机 10 秒复活**：即使上游 GitHub 仓库被删或完全断网，换新电脑拉下你的个人库，执行一条 `braindock restore`，即可自动重建派生 FTS5、逐文件验哈希还原所有 `archived` 外部 Skill 并输出即贴即用的 MCP 与 Hook 配置，无缝接回原来的工作流。

---

## 四、个人分层治理：兼顾“不用每次都审”与“防注入篡改”

- **L1 线索层（`inbox/notes/YYYY-MM-DD.md`）**：随手备忘、会话摘录与纠偏线索经 `kb_clue` 直接落盘（单行 ≤500 字、拦截秘密形状与 frontmatter 注入），**零人工打扰**，永不污染正式规则。
- **L2 正式知识/规则层（`wiki/`、`principles/`、`experience/`）**：坚持 `draft-only` 红线；日常草稿攒在 `inbox/*.md`，定期用 `batch-review` 集中看 diff 与 sha256，1 分钟一键批量 `approve / reject / skip`。
- **两档检索可见性开关（`governance_mode`）**：
  - `strict`（默认）：只检索已审正式页，绝对干净；
  - `draft_visible`（个人高频推荐）：正式 `hits` 依然 100% 仅含已审知识，同时独立返回 `draft_hints`（显式标 `trust="unreviewed_draft"`，自动过滤秘密与已拒草稿），做到**“刚记完下个会话立刻能查到，又绝不破防篡改底线”**。

---

## 五、端到端个人生命周期闭环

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

## 六、在 2026 生态中的差异化定位

| 对比维度 | 云端/重型记忆层（Mem0 / Hindsight / Graphiti / OpenViking） | 轻量本地记忆工具（KRouter / QMD / Basic Memory） | **BrainDock（本仓库）** |
|---|---|---|---|
| **写库模型成本** | 高（重度 LLM 事实抽取） | 0 或低 | **0 模型 Token、纯 Python 标准库** |
| **存储与可读性** | 托管库 / 图库 / 服务化虚拟文件系统 | 本地 Markdown | **人机共用 Markdown + Git + 可删可重建 FTS5** |
| **中文检索与拒答** | 依赖英文/通用向量或大模型重排 | KRouter 词法强；QMD 需本地大模型 | **CJK bigram + `wordness` + BM25 + 生字/库外词诚实拒答** |
| **知识 + 能力统一** | 仅 OpenViking 统一，偏重服务化 | 弱或无 | **Wiki 分层预算 + 个人 SOP 孵化 + 外部 Skill 防删库存档** |
| **换机与防注入** | 偏服务端依赖 | 较弱（易改正式页或无换机恢复校验） | **L1/L2 分层 + 秘密拦截 + CAS 审核 + `access_epoch` 即时撤权 + `restore` 离线复活** |
