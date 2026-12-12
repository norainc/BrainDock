# G0 边界验证：BM 接受写入与文件落盘分离

日期：2026-11-30。关联 KCE-001/003、V05/V09；G0 当前未放行。

续验结果：admission [16 项拒绝/污染检查](G0-admission-probe.json)全部通过；真实 Codex [7 项草稿闭环检查](G0-model-draft-live.json)全部通过；[13 项证据复核](G0-restricted-verification.json)检查了实际调用顺序、草稿读回、末次正式读回及 canonical Schema。正式 gate 汇总前，本文仍保留原始失败与限制，不自行宣布全 G0 完成。

## 关键失败

[真实 Linux BM 负向记录](G0-linux-chain.json)中，正式区是只读挂载，进程为 UID 10001、无 capabilities、无网络、只读根文件系统。对 `published/Reviewed.md` 发起 `bm_write(..., overwrite=true)` 后：

1. BM 返回 `is_error=false`，称已更新并给出新 checksum。
2. 后续 bm_read 返回 `DENIED_TEST`，保留 `status: verified`、`revision: 1`。
3. 宿主实际正式 Markdown 的 SHA256 仍等于准备阶段批准夹具 hash。

所以 OS 只读边界保护了磁盘，但没有保护原始 BM 的“正式读取视图”。不能把文件未变或调用退出 0 当作写入被拒绝、数据已持久化或授权正确的证明。该失败没有通过重命名测试或更改阈值消除。

同一记录中，经符号链接写入返回 `ALREADY_EXISTS`。它只证明该次调用失败，不是路径权限拒绝的充分证据；不将原始 JSON 的该项 Pass 升级为隔离验收。

## 固定版实现核查

主 agent 与独立 review-code 核对了已安装 BM 1.0.0 的代码：

- `services/note_content_writes.py:679–702` 在 accepted transaction 中提交修订后进入后处理。
- `index/note_content_materialization.py:709–750` 明确 production 必须异步物化；测试模式即使同步物化失败，也记录失败后返回 accepted。
- `services/note_content_reads.py:138–144` 和 `mcp/note_reads.py:170–184` 优先返回已接受的 DB payload/DB checksum。
- `materialization_workers` 仅控制正整数并发数；固定 CLI 未发现可将接受改成落盘后成功或切成安全只读视图的公开开关。

因此不使用 test_mode、修改第三方 DB、monkeypatch 或放宽正式区权限作为修复。

## 已增加的限定合成 PoC

[admission PoC](g0_admission_mcp.py)仅为两个固定夹具地址服务，不是通用产品网关：

- 模型只见 knowledge_read/draft_write；不暴露原始 BM write/edit/delete/move/project 或资源转发。
- 写入在调用 BM 之前验证固定 inbox 地址、draft、严格整数 revision、来源及 canonical 字段；不支持覆盖、发布、角色或项目选择。
- 正式读取比较实际 BM 正文与权威文件的同一份字节；不能只相信 BM 自报 checksum。最终输出正文及元数据由已核验的权威字节构造，不转发其他 DB 元数据。
- 接受写入后等待并检查实际文件及读回结果，未持久化不能声称完成。
- [出站工具记录](G0-admission-wire.json)显示正确调用参数下只暴露两个 gate 工具及受限资源/用户输入接口，无 shell、view_image、子 agent 或 goals。

[首次 gate 探测](G0-admission-probe-initial-errors.json)存在 5 个失败断言：SDK 将 ValueError 当作内部故障并隐藏详细错误，不能据此宣布稳定错误码已通过。后续改用 SDK 的 ToolError；严格 revision 类型、禁止不一致 wire 参数等评审发现已修正。**是否通过以最终复测文件为准，旧失败不覆盖。**

可信测试驱动的 `--poison-backend` 用公开 BM 接口主动污染临时派生状态；此开关不是 MCP 参数，模型不能使用。需要验证 gate 在磁盘未变而索引已污染时拒绝输出，并在重启后重新检查。

## 启动与状态目录限制

原 [Linux 启动失败](linux-chain-index-initial-failure.json)来自 BM 对 Windows 绑定 `/state` 执行 chmod，非 root 无权改变该挂载目录模式。G0 改用归 UID 10001 所有的 tmpfs 派生状态，不提权、不改 Windows ACL。该状态退出后丢失，仅用于索引可重建的合成验证，不是事件数据库或生产持久化方案。

原 [设置导入失败](linux-chain-fastmcp-import-failure.json)说明 FastMCP 检查更新参数是 `off`，不是布尔 `false`；已按固定版设置修正。

[调试记录](G0-poison-debug.json)还观察到新状态启动后的首次 bm_read 可返回 NOT_FOUND，随后写入已被接受。启动就绪不能只看 MCP initialize；新 [容器入口](g0_bm_container_start.py)在同一派生状态运行公开 `project index main`，标准输入与协议通道隔离，成功后才启动 MCP。索引冷启动成本与请求内检索延迟须分别测量。

2026-11-30 恢复时，Docker 后端未运行导致 [复测](G0-admission-probe-indexed-retest.json)在连接引擎前失败；已启动既有 Docker 环境，未安装新组件或更改隔离策略。后续启动/污染拒绝/真实模型写入仍须保留成功或失败实测，不能用脚本存在代替。

## 已独立闭环的 V05 子项

主 agent 审阅 cheap-code 准备的自主 MIT Skill 夹具，使用已固定的 APM 0.39.1 [安装到 Codex target](G0-skill-proof-apm-install.json)。[真实模型记录](G0-skill-live.json)中，显式选择 gpt-6.1-sol，用户提示未包含 Skill 内标记，模型最终 JSON 正确返回 `status: draft` 和对应 `skill_proof`。

该结果证明这份合成 Skill 被实际加载。记录中未观察到 MCP/shell 调用，但当时未关闭 goals，不能将其 scope 字段中的“no model tools”扩大为全部工具均不存在。后续 helper 的表述已收窄，不伪造重跑结果。

## 尚未认证

该 PoC 不具备完整受控 review/access_epoch、通用路径/链接竞态防护、并发撤权、写入/输出预算、持久事件或生产日志策略。gate 在宿主运行；即使模型工具集合受限，也不能把它描述成整个 Codex 进程已在 Linux 容器内隔离。

正式接入仍需 KCE 受信入口、进程/启动边界及完整 A10/A11。原生 BM 直接写正式区的模式不可上线。G0 要证明安全组合可实现；G1/G2 的完整产品标准不前置伪造，也不豁免。

下一步：完成 gate/污染拒绝复测，执行真实模型 draft 创建和读回，形成最新 V01–V09 放行矩阵。Claude 模型交互继续按 ADR-019 后置；DSH、Private Git 远端和 A12 未测部分如实保留。
