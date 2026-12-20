# 16 · 开发路线图与可执行任务

时间仅建议工作分解，不承诺工期。前置门禁优先于日历。表格定义任务范围，当前执行状态在 AWR；初始版本没有实现，现已有 KCE-004 离线基础实现。G0 完成前只允许合成 PoC、文档及验证脚本。

| 任务 | 优先级 | 依赖 | 实施交付 | 验收 |
|---|---|---|---|---|
| KCE-001 | G0 | — | 环境、版本、许可证、真实 Harness feature matrix | V01–V09 |
| KCE-002 | G0 | 001 | BM/Obsidian/Git 合成闭环 + APM dry-run/rollback | V02–V04 |
| KCE-003 | G0 | 001 | native/proxy/recommendation PoC；AWR、DeepSeek 识别；安全验证 | V05–V09 |
| KCE-004 | P0 | G0 | repo 初始化、域配置、schema validators、fixtures、CI | A01,A10 |
| KCE-005 | P0 | 004 | BM adapter、同 Vault、Git sync/index reconciliation | A02,A03 |
| KCE-006 | P0 | 004 | Observatory event_log、采集 API、日志脱敏、report 基础 | A07,A10 |
| KCE-007 | P0 | 005,006 | draft/review/revision/lineage refs、立即失效 | A04,A11 |
| KCE-008 | P0 | 007 | Wiki section、capture/distill 草稿、证据链 | A05 |
| KCE-009 | P0 | 006,008 | Router、heat score、fallback、检索 eval | A05,A06,A07 |
| KCE-010 | P0 | 004 | capability manifests、registry、APM 版本/回滚、最小 Skills | A08 |
| KCE-011 | P0 | 006,010 | Composer discovery、依赖/预算/权限、模式选择 | A09,A12 |
| KCE-012 | P0 | 009,011 | Claude/Codex 接入、DeepSeek 验证或明确阻塞、AWR边界 | A03,A13,A14 |
| KCE-013 | P0 | 005,007,010 | Git 冲突、备份恢复、离线、重建 | A17 |
| KCE-014 | P0 | 009,011,012,013 | 真实基线评测、安全回归、MVP 发布记录 | A01–A14,A17 |
| KCE-015 | P1 | G2 | Lineage weekly report、变更影响分析 | A15 |
| KCE-016 | P1 | G2 | Skill Evolution weekly + Eval/PR/审批/回滚 | A16 |
| KCE-017 | P1 | 015,016 | 调度幂等、故障重试、增量 Wiki 维护、可选 AWR adapter | A15,A16 |
| KCE-018 | P2（Frozen / ADR-058） | G3 | 企业 SSO/RBAC/ACL、远程服务、审计及安全评审（按 ADR-058 冻结归档，暂不维护） | A18 |
| KCE-019 | P2 | G3 | Observatory UI、聚合分析及可选中心同步 | A19 |

## 个人单域优先演进路线（ADR-058，2026-12-19 起）

按 [ADR-058](19-ADR.md#adr-058--accepted-design2026-12-19个人单域优先基线personal-first企业模块冻结与分层治理)，v0.x 聚焦个人单机闭环；企业多租户/多 OS 账号/A18 门禁冻结，不再阻塞个人版发布。

| 任务 | 阶段 | 依赖 | 实施交付 | 验收门 |
|---|---|---|---|---|
| KCE-P00 | Phase 0 | ADR-058 | 落盘 ADR-058，同步 README / 路线图 / 追踪矩阵，冻结企业门禁并验证既有 CI 零回归（已完成） | CI 全绿 |
| KCE-P01 | Phase 1 | P00 | 独立派生 SQLite FTS5（仅索引已批准快照）：CJK bigram + `wordness` + 字段加权 BM25 + 本地诚实拒答 + 1k 笔记对照评测（已完成） | P-G1 |
| KCE-P02 | Phase 2 | P01 | 个人分层治理：L1 线索轻量写入（`inbox/notes`）+ L2 极简批量审核 CLI + `strict/draft_visible` 两档检索开关（已完成） | P-G1 |
| KCE-P03 | Phase 3 | P02 | 只读型轻量 Prompt Hook（高置信极短 `quick` 摘要唤醒，零写权）+ 同库轻量关联边（`wikilink`/`supersedes`/`cocite`）（离线合成已完成） | P-G2 |
| KCE-P04 | Phase 4 | P03 | BrainDock 产品理念宣言、3 个声明式种子 Skill、`kb_clue`/`--derived-fts` 网关接线与独立只读 Hook 启动器（已完成） | P-G2 |
| KCE-P05 | Phase 5 | P04 | 个人工作台一键初始化（`braindock init`）与四问过滤器个人 Skill 孵化器（`braindock skill candidates/propose`）（已完成） | P-G2 |
| KCE-P06 | Phase 6 | P05 | 外部 Skill 双模映射/防删库存档（`reference`/`archived`）与换机一键离线恢复（`braindock restore`）（已完成） | P-G2 |
| KCE-P07 | Phase 7 (v0.2) | P06 | 交互式终端批量审核 `batch-review --interactive`（彩色 diff、`y/n/s/q`、非 TTY fail-closed、审批前 TOCTOU CAS 复核）（已完成） | P-G2+ |
| KCE-P08 | Phase 8 (v0.2) | P07 | 可选语义向量检索插件槽位 `SemanticVectorIndex`（`EmbeddingProvider` 协议、默认关闭、禁静默云调用、硬拒答不绕过、故障降级 FTS5）（已完成） | P-G2+ |
| KCE-P09 | Phase 9 (v0.2) | P08 | Harness MCP 配置只读校验与安全合并安装 `braindock harness check/install`（默认 dry-run、原子写入、`.bak` 备份、保留既有服务）（已完成） | P-G2+ |

### 个人版阶段门禁（Personal-First）
- **P-G1（个人核心闭环）**：`KCE-P00`–`KCE-P02` 通过；派生 FTS5 在 1k 合成库上 Recall@5 与中文拒答率不低于旧基线且热 p95 ≤ 500ms；撤权即时失效、索引损坏 fail-closed、L1 不污染 L2、秘密拦截与全量 CI 通过。
- **P-G2（个人版 MVP）**：`KCE-P03` 通过；只读 Prompt Hook 零写权、低置信零注入、关联边不绕过撤权与枢纽页过滤、日志无 query 原文；沿用 ADR-057 固定 `recommendation_only`，不虚标 Token 节省。

## 阶段门禁

2026-11-29 用户时序调整（ADR-019）：Claude Code 模型交互及其参与的跨 Harness/Token/AWR 实测，后置至系统开发完成后，在用户另一台电脑完善验收。下方 G0 的 Claude/Codex 双客户端前置要求按此调整：其余 G0 通过后可进入 P0，Claude 认证缺口不单独阻塞开发；Claude 子项保留 Deferred/Not tested，最终兼容声明仍需实测。2026-11-30 已完成 [限定 G0 放行](evidence/G0-GATE-20261130.md)（ADR-026），可进入 KCE-004 的本地离线合成域开发；真实库接入及完整产品安全/效率仍受下方 G1/G2 门禁约束。
- G0 技术可行性：18-FEASIBILITY 的关键依赖已记录实测；Claude/Codex 与基础组合必须通过，未支持功能有明确 ADR 和安全降级。DeepSeek 未确认可记录 Blocked，但不得把全 Harness 兼容标为完成。至少确定真实工具暴露模式可测，否则效率主张仍待验证；确认 AWR 项目身份。
- G1 Foundation：A01,A02,A04,A07(事件采集部分),A08,A10,A11,A17(基础恢复) 通过。此时有安全知识草稿/发布闭环，能力可分发；事件采集从第一天启用。
- G2 MVP：A01–A14,A17 全部执行；A13 若 DeepSeek 身份未知则单独标 Blocked 并注明仅 Claude/Codex MVP；A14 若 AWR 未安装则标独立兼容未验证。A12 至少一种 lazy 模式实测通过效率门槛，否则只可发布功能预览，不能称完整效率 MVP。A06/质量和安全不可豁免。
- G3 周治理：A15/A16 通过，批处理幂等、人工发布、即时撤权不被批处理延后。P2 企业部署必须另外通过 A18。

## 验收证据
每项任务写 `docs/evidence/<id>.md`：环境、版本、命令、预期、实际、失败日志（去敏）、样本、结论、回滚。用 AWR 管理实际任务状态（验证后），本路线图只定义范围及依赖，不维护重复运行状态。
