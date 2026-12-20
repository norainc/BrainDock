# BrainDock / KCE 研发进展与历史阶段状态

本页保存 BrainDock（原 KCE）自 G0 起的阶段性验证记录与当前状态；完整追踪映射见 [21-TRACEABILITY.md](21-TRACEABILITY.md)，架构决策见 [19-ADR.md](19-ADR.md)。

## 当前状态（2026-12-20 · Personal-First 基线 · v0.2 个人体验演进）

- 按 [ADR-058](19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理)，v0.x 聚焦**个人单域跨 Harness 知识与能力工作台（BrainDock）**；企业多租户模块（`packages/kce_core/enterprise/`、KCE-018 及 A18/企业门禁）冻结归档（保留代码与测试，不阻塞个人版演进）。
- 已完成个人版 10 个迭代阶段（`KCE-P00`–`KCE-P09`）及 DX 增强（`04b76bf`/`1e85d08`）：
  - `KCE-P00`：ADR-058 落盘与企业门禁冻结。
  - `KCE-P01`：独立派生 SQLite FTS5 + CJK bigram + `wordness` + BM25 + 诚实拒答；1,000 篇合成笔记对照 Top-1/Recall@5 `20/20`、对抗拒答 `10/10`、p50 `30.80 ms`（[KCE-P01 证据](evidence/KCE-P01.md)）。
  - `KCE-P02`：L1 线索轻量写 + L2 极简批量审核 `batch-review` + `strict / draft_visible` 两档检索开关（[KCE-P02 证据](evidence/KCE-P02.md)）。
  - `KCE-P03`：只读型轻量 Prompt Hook + 同库轻量关联边 `wikilink`/`supersedes`/`cocite`（[KCE-P03 证据](evidence/KCE-P03.md)）。
  - `KCE-P04`：产品理念宣言、3 个声明式种子 Skill、网关 `kb_clue`/`--derived-fts` 接线与独立 `scripts/braindock-hook.py`（[KCE-P04 证据](evidence/KCE-P04.md)）。
  - `KCE-P05`：`braindock init` 一键初始化与四问过滤器个人 Skill 孵化器 `braindock skill candidates/propose`（[KCE-P05 证据](evidence/KCE-P05.md)）。
  - `KCE-P06`：外部 Skill 双模映射/防删库存档（`reference`/`archived`）与换机一键离线恢复 `braindock restore`（[KCE-P06 证据](evidence/KCE-P06.md)）。
  - **DX 增强（`main`）**：零源码仓模块入口 `kce_core.entrypoints.{mcp,hook,reviewer}`、`braindock status` 只读体检与 `braindock overview` 静态 HTML 总览页（零常驻服务、符号链接防逃逸）。
  - `KCE-P07`：交互式终端批量审核 `batch-review --interactive`（ANSI 彩色 diff、`y/n/s/q`、非 TTY fail-closed、秘密拦截与审批前 SHA-256 TOCTOU 复核）（[KCE-P07 证据](evidence/KCE-P07.md)）。
  - `KCE-P08`：可选语义向量检索插件槽位 `SemanticVectorIndex`（`EmbeddingProvider` 协议、纯标准库本地 `LocalCharNgramEmbeddingProvider`、默认关闭、禁静默云调用、硬拒答不绕过、故障自动降级 FTS5）（[KCE-P08 证据](evidence/KCE-P08.md)）。
  - `KCE-P09`：Harness MCP 配置只读校验与安全合并安装 `braindock harness check/install`（默认 dry-run、保留既有服务、`.bak` 备份与原子替换）（[KCE-P09 证据](evidence/KCE-P09.md)）。
- **当前全量离线 CI**：`ci/check.py` 退出码 `0`，**383 项测试（382 通过、1 项因本机卷无 8.3 短文件名跳过，耗时 110.37s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。
- **尚未声明通过的边界**：沿用 [ADR-057](19-ADR.md#adr-057--accepted-design2026-12-18v01-固定-recommendation_only-且不放宽-a12-门槛)，`composer.mode` 固定 `recommendation_only`，不宣称工具延迟加载省 Token；真实个人笔记库长期盲评待实机运行后补充。

---

## 历史研发记录（G0 / KCE-004 – KCE-019）

- **G0（2026-11-30）**：完成合成域基础组合、Codex draft 读写、APM Skill 加载与观测验证；保留原生 BM 异步物化污染失败记录。
- **KCE-004 – KCE-006**：完成离线配置与 Schema 校验、固定 project 的 Basic Memory Adapter、单域脱敏事件库与日/周报基础。
- **KCE-007**：实现受控候选、`python -I scripts/kce-reviewer.py` OS 审核身份、版本 CAS、来源依赖与即时撤权。
- **KCE-008 – KCE-009**：实现 `WikiService`（`quick/detail/evidence/full` 切片与保守字节预算）与 `KnowledgeRouter`（热度派生、纯相关性探索槽、过期 `evidence_required`）。
- **KCE-010 – KCE-012**：实现 C0 能力目录与 APM 0.39.1 只读审计、`CapabilityComposer`（`recommendation_only`）以及受控 `scripts/kce-mcp.py` stdio 启动器。
- **KCE-013 – KCE-014**：完成本地双 clone 冲突、独立密钥 AEAD 加密恢复、跨进程协调锁 `.knowledge/commit.lock` 与 `BoundedCommitStream` 提交前复核；2026-12-17 1,000 篇 33 任务三轮真实 stdio 基准 hot p95 `484–499ms`、full p95 `738–764ms`；2026-12-18 A12 实测未达标，按 ADR-057 固定 `recommendation_only` 并保留 Fail 现场。
- **KCE-015 – KCE-019**：完成离线合成 Lineage 周报、Skill Evolution 确定性 Eval/回滚、无守护周治理调度与只读 AWR 适配、离线合成企业准备（已按 ADR-058 冻结）及同源静态只读 Observatory UI。
