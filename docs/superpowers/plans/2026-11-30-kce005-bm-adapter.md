# KCE-005 · 受控 Basic Memory Adapter 实施计划

目标：在固定 BM 1.0.0 / MCP SDK 2.3.0 上完成可复用的公开接口 Adapter，验证合成 Vault 的草稿、正式读视图一致性及外部 Git 同步后的索引协调。依赖 KCE-004；验收映射 A02/A03 的基础子项，兼顾 A04/A10/A11 的前置负测，不声称这些整项通过。

沿用已批准 docs/02/03/13/15/20、ADR-013/015/020/025/026/027。用户继续开发且暂不提交；本任务不改全局配置、不安装、不部署、不接真实资料。不直接复用 G0 两地址服务，也不暴露原生 BM 工具给模型。

## 接口与文件

- `packages/kce_core/adapters/basic_memory.py`：固定 project 的 MCP response 映射，仅 read/create；公开工具名 bm_read/bm_write，不允许调用者选择 project、工具名或 overwrite。只消费结构化字段，错误不泄漏原始响应。连接和索引进程由受信 launcher 管理，不接受知识内容提供命令。
- `packages/kce_core/knowledge.py`：`ReadGrant`、受信 `grant_lookup(id)` 注入接口、`KnowledgeAdapter.read(id)` 和 `create_draft(relative, content)`。批准记录只由受信环境提供；本任务不建审批 DB/模型审批接口。正式读取前后复核 grant、文件/hash、canonical id/revision/status；BM 实际 content 和 checksum 都须匹配。无缓存。删除、撤回 grant 或外部修改立即拒绝。
- `packages/kce_core/reconciliation.py`：只读 Git 干净/冲突检查，索引协调的前后 raw-file hash 和受信 index callback。外部 pull/merge 由用户既有流程负责；不自动联网、提交、重置或覆盖冲突。索引改写保留文件并返回冲突；不回滚丢弃用户变更。
- `tests/test_basic_memory.py`：确定性 fake backend 注入失败、伪 checksum、污染、撤回、变更、accepted 未落盘；验证拒绝前后实际调用数。真实 BM 不进入普通 CI。
- `docs/evidence/kce005_live.py`：受限固定容器/合成域集成驱动，使用已审环境；不修改历史 G0 夹具。公开 CLI index/reset 仅新建可丢弃派生状态，禁止真实库。
- `ci/check.py`：发现全部 `test_*.py`，保留源码及示例检查；不引入模型评测。

## 实现边界与取舍

直接原生写接口不能保证正式视图，已被 G0 否决。选择“受信批准记录 + 原始文件 + BM 实际结果”三方一致性，不仅检查 BM 自报 hash。BM 不可用时可返回 unavailable；本轮不增加第二套正文索引或绕过批准的 fallback。批准记录持久化、CAS、access_epoch 权威存储和完整并发发布属于 KCE-007；当前受信回调只是接口，不允许用知识 frontmatter 自称批准。

草稿必须 inbox 下 `.md`、无链接、canonical draft/revision=1/来源非空，禁止覆盖和重复 ID；使用 embed:false 避免自动向量出口。BM 接受之后必须确认文件、canonical 内容与正文一致，才返回 persisted。物化超时返回 unavailable，不自动重试副作用，原 accepted 状态不得称成功。一个 Adapter 内串行创建；跨进程竞态和 Harness/OS 全链路仍需部署门禁，当前不对外提供写 CLI/MCP。

受信 grant 含安全域、ID、相对路径、publication revision、文件 SHA、access_epoch、reviewer。grant_lookup 每次重取；默认拒绝，无原生资源/搜索输出透传。路径保持 KCE-004 的固定根语义，进一步拒绝任何 symlink/junction 路径组件。知识正文永远为数据。

## 执行与验收顺序

实测修订（ADR-028）：BM 固定版会去除候选正文末尾空白。写入前显式完成同样规范化，返回 `normalized` 标记；其后正文一致性比较仍严格，正式读取和批准 hash 不做此转换。规范化结果必须在发布前经人审。

1. 认领 AWR KCE-005，消费当前上下文并保存 checkpoint。
2. 先建失败测试：越界/非 draft/缺来源/已有文件/重复 ID 不调用后端；索引污染、失效批准、错误响应/缺依赖不泄漏；accepted 未落盘不得成功；Git dirty/conflict 和 index 改写停止。
3. 实现上述最小接口，跑全部确定性检查；新增缺陷先复现再修。
4. 新建合成 Vault，在既有无网络、非 root、正式区只读/inbox 可写容器中执行真实 BM。覆盖正常读取/草稿、原生正式视图污染后 Adapter 拒绝、删除/批准变化、公开重索引后匹配。原失败日志保留。
5. 使用既有 G0 合成 Git 版本创建新副本，验证同 revision/hash、dirty 停止、重索引文件不变。真实远端、Obsidian UI 和模型兼容不在本轮重做；引用原始 G0 证据并明确未覆盖项。
6. 独立 review-code 只读评审；主 agent 修复并复跑。更新 docs/15/19/21、任务证据、内容快照和 AWR。回滚为停止调用新增 Adapter；不对历史知识执行迁移或自动恢复覆盖。
