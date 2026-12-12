# G0 持续推进检查点

日期：2026-11-29。关联 KCE-001，后续 KCE-002/003；不是 G0 放行记录。

用户要求持续完成 KCE 后，本轮恢复了项目 AWR 会话，读取 Workspace 与项目约定，并进行了独立只读评审。用户随后清除了持续目标；本轮停止新增工作，保存 checkpoint。KCE 未完成，G0 未放行，任务状态没有据此改为完成。

## 独立评审与主 agent 核查

评审角色 review-code，由 Codex 子 agent 承担，不编辑文件、不联网、不写 AWR。主 agent 已核对其主要发现与 docs/16–18、现有实测记录：

1. V05 仍缺真实可用客户端写入合成 draft、读回及 APM Skill 实际发现。现有模型读回和 Skill 安装文件不能替代这两项。
2. Linux 沙箱的 68 项检查与宿主 Codex/BM 模型链路仍是两组独立证据，不能据此宣称实际接入链全部隔离。至少补一次实际 BM/受限执行链的正反 smoke；接入真实资料前保持硬门禁。
3. 需收敛一份最新 V01–V09 矩阵，修正入口旧摘要。原报告和原始失败继续保留。
4. DSH 实际注册/读回可补；尚未通过时按 docs/16 明确限定，不把 probe 称为模型兼容。
5. 完整发布审核、撤权/缓存并发、事件恢复、1k 笔记性能、30+任务三轮 A12 属于 G1/G2 实现后验收；不能为通过 G0 声称它们已经完成。Claude 时序仍按 ADR-019。

## 本轮已取得的新增证据

- [DSH CLI 实际 help](G0-dsh-cli-help.json)、[headless help](G0-dsh-headless-help.json)、[实际默认配置](G0-dsh-headless-config.json)已在独立 DSH_HOME/USERPROFILE/APPDATA/LOCALAPPDATA 读取，不加载真实用户 profile。没有执行默认配置内的指令或发起模型调用。
- [MCP-only 出站工具观测](G0-codex-mcp-only-wire.json)：通过固定版 CLI 已有 feature 开关关闭 shell、multi-agent、view_image 和 image_generation 后，本地 provider 实际请求不含宿主 shell/文件/子 agent 执行工具。仍保留受限 MCP 资源工具和工作目标工具；不是完整权限或真实模型写入验收。
- Linux BM 候选依赖已安装到 `runtime/g0/linux-bm/site`，不修改全局环境或 Docker 镜像。160 个分发包锁版本并要求哈希，既有版本均保持不变；新增 jeepney 0.9.0、SecretStorage 3.5.0、uvloop 0.23.0 的官方 PyPI 来源、许可和发行哈希见 [审查记录](G0-linux-new-dependency-audit.json)。
- [复用 wheel 记录](G0-linux-reused-wheels.json)：pybars3/PyMeta3 使用此前已审核源包构建缓存内的纯 Python `py3-none-any` wheel，不重新执行未审源包构建。LGPL/MIT 许可记录保留；未来打包分发仍需履行对应许可义务。
- 使用已存在的固定 Python 容器镜像读取安装元数据，BM/FastMCP/MCP 为 1.0.0/4.1.3/2.3.0。**这仅是安装/版本读取，Linux BM MCP 启动和实际隔离读写尚未运行，不能标 Pass。**

## 恢复后的可执行顺序

1. 在固定镜像中运行真实 Linux BM，配置、索引、缓存只写隔离 state；合成正式区先完成规范化，再只读挂载，inbox 独立可写。测试读取、草稿写入、正式区写拒绝、跨域路径/symlink 拒绝，保留正反结果。
2. 对 MCP-only CLI 出站工具集合做完整断言，保证无其他执行/文件入口；然后由真实 Codex 在上述受限域写入并读回 draft。写工具保留真实非只读注解，使用原生、明确限于合成服务器的授权配置，不伪装 readOnlyHint，不扩大用户全局权限。
3. 用经审核的自主合成 APM 包安装 Skill，固定版 Codex 实际发现并产出只存在 Skill 内的标记；不将文件存在当作发现成功。
4. 收敛最新 G0 放行矩阵、明确 DSH/Private Git 远端/原生 lazy 的限制，按证据更新 KCE-001/002/003 的真实状态。未正式放行前不进入 KCE-004。

本轮未创建产品功能、未初始化主仓 Git、未连接真实远端、未部署、未修改用户凭据。AWR checkpoint 与运行会话结束记录另存；源任务保持原状态。
