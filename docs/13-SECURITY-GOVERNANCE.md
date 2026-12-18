# 13 · 安全与治理

## 威胁模型与域隔离
| 风险 | 必须的控制 |
|---|---|
| 企业知识进入个人仓库 | 独立 OS 账号/沙箱、文件根目录、网络与 Git remote；禁止跨域自动同步，来源审核 |
| 模型越权读取/写入 | 进程域绑定、可信凭证、默认拒绝、文件根校验、授权检查先于候选生成；发布需独立人审入口 |
| Prompt injection | 知识/外部网页/MCP 结果均为数据；不执行嵌入指令；工具只在权限和输入验证后调用 |
| 第三方 Skill/MCP 恶意代码 | 来源、版本/hash、许可和静态扫描；沙箱、网络白名单、最小权限；不执行未审 hooks |
| 密钥泄漏/Git 历史 | secret scanning、ignore、独立密钥存储；发现后撤销与历史/备份清理流程 |
| 云模型外传 | 独立模型供应商授权清单、网络出口策略；本地文件不代表模型本地 |
| 缓存泄漏/撤权滞后 | 域+版本+access_epoch 缓存键、同步失效、fail closed |
| 事件/日志泄漏 | 无 query 原文、代码、参数/输出；短保留、独立数据库；公司审计按制度 |
| 同步冲突/恶意路径 | 原子写、revision CAS、Git 禁止自动覆盖、路径和 symlink 校验 |

## 角色
reader：正式知识只读；contributor/agent：只可创建草稿及更新建议；reviewer：人审发布、降级、撤销；admin：配置、备份、策略与授权。P0 单用户仍按独立操作入口与本地进程凭证落实（不声称多人企业 RBAC）；P2 企业 SSO/OIDC、文档级 ACL、审计、DLP 及租户运维。日志只记录必要 ID 和结果，不记录敏感内容；企业审计与个人观测独立。

## 数据流规则
home personal -> personal Git allowed；company -> company Git only；company machine -> personal 仅明确公司政策许可且隔离环境，默认拒绝。Public 素材按许可证各自独立引入。不得以 AI 总结/脱敏作为所有权转移依据。第三方外发 API 需要所属域明确许可。

## 审核与发布
提交草稿时记录来源、归属、敏感级别、版本及验证状态。人工审核通过后 CAS 发布；不得由生成者自行授予 reviewer。权限撤销和泄漏立即停用访问、清除派生缓存、轮换密钥；日志/备份按策略隔离清理。正常归档保留历史，泄漏不是普通归档。

## P0 / P2 边界

G0 执行边界补充（ADR-015）：单一 Administrator 身份下的不同目录不能证明隔离。agent 若有正式区任意文件写权，就能绕过 draft-only；必须用 OS 身份或可验证沙箱落实 inbox 写入/正式区只读，reviewer 通过独立通道发布。Obsidian/Git 对已发布文件的外部变更需隔离复审，所有摘要/正文输出前核对有效 hash、review 与 access_epoch；不得仅依赖异步 watcher。上述均需真实负向测试。本段原“目前尚未通过”为G0当时状态；当前限定合成验收关联见文末，不能据此推断完整生产安全已认证。

P0 证明两个合成域独立运行、目录和配置拒绝、只读/草稿分权、删除即时生效、模型出口默认拒绝未经批准工具。不能将 P0 本地权限机制作为企业多用户隔离认证。P2 部署前必须独立安全评审、真实用户权限测试、灾备演练及公司审批。

## KCE-007 执行拓扑与实测边界

本轮固定无网络容器实测三个身份：UID 10003 是不可信模型执行空间，仅挂 inbox，不含正式正文、批准记录、派生索引或 Docker socket；UID 10001 是受信 contributor/read gateway，正式区和控制区只读、inbox 可写；UID 10002 为独立 reviewer，持有受控写权。UID 10001 的整个只读 Vault 不可直接交给模型，否则原始文件读取会绕过撤权；“只读”不是读取授权网关。各身份独立临时 runtime/profile，禁止模型启动或切换 reviewer。

审核指纹来自实际 Windows SID 或 POSIX euid 加域的 SHA256，不信任 USER/USERNAME/角色参数。Windows SID 经系统绝对路径 whoami 读取。审核入口与 BM 子进程均使用 Python `-I`，不从当前目录、PYTHONPATH 或调用方发现的发行元数据加载第三方代码。可信 Python、源码、Schema、部署配置、审核策略及其父目录必须由部署者保护，模型不能写入。

上述 25 项 OS 检查和 Windows BM 子实验只认证合成夹具。当前没有正式部署经过认证的 Harness dispatcher、Windows 多用户 ACL 或完整网络防护，不能接真实资料。完整 A04/A10/A11/G1/G2 仍需后续集成验收；CLI 不作秘密扫描或语义许可判断。详见 [证据](evidence/KCE-007.md)。


## KCE-014 当前限定验收关联（2026-12-08）

[功能证据关联](evidence/KCE-014-functional-bound-second-20261208.json)及独立评审核定A04固定API/真实独立UID角色、A05 Wiki输出与失效、A07合成事件语义、A09 recommendation-only功能的各自条文条件。A01同schema双域关联也已有原始执行与当前源绑定。这些限定功能Pass不代表真人审核认证、Windows生产dispatcher、完整A10/A11或G1/G2通过。

[有限秘密形状扫描](evidence/KCE-014-secret-shapes-20261208.md)实际扫2200合成文件，只有8类已知形状和9canary，不是全面secret scan/DLP。原生CLI自动插件fetch的实际出口失败与ADR050保留；配置缓解不等于OS全出口。实际模型路由、全部输出面和外部设备等未验条件仍约束真实资料及发布。

## KCE-018 企业身份、ACL 与审计链离线合成准备（未授权生产）

`packages/kce_core/enterprise/` 与 `migrations/005_enterprise.sql` 提供离线合成的 SSO/OIDC HS256 验签（拒绝 `alg=none`、伪造签名、错域、过期与已撤令牌）、文档级 ACL + RBAC + 密级校验（默认拒绝、即时撤权递增 `access_epoch`）、模型出口与备份恢复门禁及防篡改 SHA-256 哈希链审计库（`enterprise.sqlite3`，不记录原始正文/查询/明文 PII）。`build_enterprise_readiness_report` 显式保留 `enterprise_production_authorized=false`、`independent_security_review="pending"`、`g2_approved=false`、`g3_approved=false`；未获公司明确授权与独立安全评审前，严禁连接任何真实企业系统或资料。
