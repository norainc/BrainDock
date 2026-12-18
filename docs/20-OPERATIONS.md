# 20 · 运维、同步与恢复

## 本地初始化
个人 OS 用户下创建分离的 `knowledge`、`agent-kit`、`kce-core`、`runtime`；公司仅独立授权环境。Vault 与 BM 指向知识目录，索引和日志存 runtime；配置模板 `examples/deployment.yaml` 仅 KCE 提案，不是第三方配置。gitignore runtime、`.env`、密钥、Harness 登录凭证及本地生成索引。第三方软件先固定版本并验证许可证。实际安装命令 G0 输出。

KCE-014当前stdio启动（仍未通过MVP门禁）在接受请求前启动固定单域BM子进程，并用公开`bm_project`的固定main/recent/1d/note/page1/page_size1只读分支确认就绪，核验`results/page/page_size/has_more`，不向模型返回元数据或开放该工具。项目索引指导或未知形状失败关闭，不自动重索引/重试；新空项目实际可返回正常空分页。该检查不是OS禁网或云路由认证，隔离profile和所属域出口约束仍必需。

同域已有事件库启动时完整预检并丢弃heat结果，只温纯结构摘要，不创建/清理/迁移；不可用维持观测降级，错域/链接拒绝。请求内仍重新读取事件及当前权限。连接与就绪开销单列，首次业务请求仍计入基准；不能把开销移到启动后宣称总端到端更快。见[本轮实际证据与未验](evidence/KCE-014-progress-20261202.md)及ADR038–044。

## Git 同步
先检查工作区→有本地变更则停止并保留差异→干净时快进拉取→校验 schema/ID/来源→重索引→确认 revision/hash 且工作区仍干净。冲突时暂停发布、人工合并。提交仅审核过的知识/能力；不使用 `git add .` 盲目纳入敏感文件；用 allowlist 和 secret scan。Inbox 是否同步由个人策略决定，默认不提交未审核内容。禁止同步 BM/SQLite 原始索引文件；每设备重建。并发修改使用 revision CAS + Git 冲突处理，禁止自动 force push。同步失败不覆盖本地有效版本，离线可读并显示 last sync。

G0 实测补充（ADR-020/021）：BM 首次索引可能补写 permalink/格式，必须在候选区先规范化、审查，再固定批准版本和提交；不能把审核后的索引写回当普通无害缓存。消费者若出现文件 diff，应保留并隔离复审，不能自动 reset/覆盖。`.obsidian/`、索引及日志不随知识正文同步。Markdown 仓库用 `.gitattributes` 的 `*.md text eol=lf` 固定换行；分别记录原始文件 hash、canonical UTF-8/LF hash 和 Git 版本，避免 Windows autocrlf 引起伪冲突。旧 checkout 在独立副本验证迁移，不修改全局 Git 配置。

## 备份恢复
建议每日加密备份 Git 工作区/remote + 已审记录，SQLite 使用一致性 backup API（不直接复制运行中 WAL 文件）；备份文件分域、限制权限、独立密钥、恢复点验证。Git 不等于完整备份（未提交/运行统计/远程丢失）。初始目标 RPO 24h / RTO 60min 仅候选，实测后确认。恢复到隔离目录，验证 HEAD/hash、重建索引、运行 smoke/ACL、核验事件统计、记录耗时；不覆盖原目录直到批准。密钥不在备份中明文保存。

本次两个合成笔记经官方 `bm reset --reindex` 重建并读回约 12.17 秒，Markdown 未变，见 [闭环证据](evidence/G0-VAULT-REPORT.md)。这只是模拟派生索引丢失，不能作为完整灾备、事件 DB 或千笔记 RTO/RPO 验收；真实 Vault 不执行该破坏性实验。

## KCE-013 内部恢复暂存（非加密备份）

本节描述初轮明文组件；续执行标准加密封存、Git bundle及真实沙箱边界见下一节和ADR-037。此前把“暂不提交”扩大为禁止合成Git的解释已更正，不继续等待例外答复；历史未验措辞对应当时状态。

`kce_core.recovery.create_snapshot(store, relative, knowledge_root=..., capability_root=..., knowledge_files=[...], capability_files=[...])`仅供受信运维。目标位于该域EventStore runtime内，三个源根必须独立；显式选择的知识Markdown、能力Markdown/YAML/JSON及固定策略/批准收据形成有限快照。事件使用一致性backup；不包含BM内部索引、Git对象/remote或任意二进制资源。不自动扫描全目录、不执行Git/包/Hooks，不提供模型工具。调用者须停止不遵守发布锁的外部写者，保护程序/父目录/ACL，另行对完整备份范围、加密、密钥和保留作决策。

返回`manifest_sha256`须保存在受保护的独立信任位置。`restore_snapshot(snapshot, destination, domain_id=..., manifest_sha256=...)`拒绝错域、缺失/多余/篡改文件、链接、超预算及已存在的目标。成功仅表示精确恢复到`quarantined`目录，`index_state=not_rebuilt`；失败保留现场且无成功收据。恢复最后核对目标实际字节，成功才写`recovery.json`。明文暂存仅用于合成验证，不是生产每日加密备份；不在此暂存密钥或真实敏感资料。

知识正文放`knowledge/`，旧策略/批准放`audit/.knowledge/`，**禁止直接复制收据回知识控制区**。旧快照里的active不代表当前授权。受信运维必须先取得现行撤权/墓碑，独立恢复部署身份与策略，再复审需要重新发布的内容。模型不得自行bootstrap、搬收据或激活。索引用固定BM1.0.0官方接口在新profile重建，经reconcile验证文件不变；索引不可用返回UNAVAILABLE，不旁路原文读取。无Git/远端时本地已审读仍可用；无法知晓离线期间另一设备新撤权，不宣称全局即时同步。

本轮实际单笔记/单惰性Skill/单事件恢复与新索引读回约8.82秒；只为小夹具测时。无Git冲突新写授权、无加密/独立密钥、真实设备与ACL灾备未验，完整A17及24h/60min候选目标不标通过。详见[KCE-013证据](evidence/KCE-013.md)、ADR-036。回退停用内部恢复调用，保留源数据、暂存、审计收据和失败目录；不自动覆盖、删除或恢复批准。

## KCE-013 加密封存与惰性Git恢复

受信运维先冻结外部写者，确认单域策略和源根。`create_snapshot`生成显式文件暂存；Git工作区有变更/冲突则停止，不reset、不自动合并/覆盖。原生`git bundle create --all`保留已提交引用；冲突现场和未提交正文另保留，Git bundle不能保存未提交内容。两合成设备的冲突以原生unmerged stages和双方commit证明，任何人工合并另审，不能以冲突文件或旧frontmatter代替批准。

`seal_files(files, destination, key_file=..., domain_id=...)`的files为逻辑路径到绝对Path映射，只接受`snapshot/...`与`git/knowledge.bundle`、`git/capability.bundle`；不扫描真实目录/凭据。先复核独立256位二进制密钥，再用固定cryptography50.0.2 AESGCM封存。密钥必须在输入和备份之外，备份不能含当前密钥原文；这是精确key混入检查，不是全面secret scanning。保留明文暂存需同等访问保护；本工具不自动清理、不承诺安全擦除。密文写后hash和密钥再次检查，失败保留密文且无sealed确认。

`unseal_files(source, destination, key_file=..., domain_id=...)`只解封到新隔离目录，错钥/缺钥/错域/篡改一律拒绝，认证前不产生明文。输出`unsealed_quarantine/approval_restored=false`不授予访问。然后对解封的snapshot调用`restore_snapshot`，把历史批准留audit；Git bundle只在新bare目录恢复、fsck、核HEAD/blob，不自动checkout。索引通过官方BM接口在新profile重建；现行撤权/墓碑仍须独立取得，不能复活旧批准。移除网络/源挂载时也不降低批准要求。

实际合成密钥在备份目录之外；Linux沙箱演练另放独立密钥卷，可信准备阶段仅CHOWN，业务UID10002无capabilities；UID10003同卷只读挂载仍应实际EACCES。该卷保留作现场，不能混入普通源码/证据归档。它证明同机Linux内核owner/权限和挂载边界，不证明真实另一电脑或Windows多用户ACL。真实remote、硬件故障、企业策略和长周期RPO仍需独立验收；演练计时及损失事件数见[KCE-013续验](evidence/KCE-013-recovery-final.md)。

大规模受信恢复可使用`BasicMemoryCLI(vault, runtime, index_timeout_seconds=600)`，该参数只准整数1–900，默认90，仅影响官方index/normalize等待。普通read/create/search仍90秒，模型/Harness配置不接收此参数。外层运维等待需覆盖实际恢复流程，第二轮容器为900秒；扩大等待不是修复检索延迟，不能作为A06性能通过。初轮外层240秒及索引UNAVAILABLE现场保留，不盲重跑或自动接管发布锁。

## 调度
Task Scheduler/cron/已有调度平台均可，初期无需额外服务。日聚合/heat；变更实时 reindex；每周 Lineage/Evolution/Wiki 维护；每月归档建议。使用固定时区（默认运行环境 timezone，聚合 UTC）；同域同 job lock、输入 snapshot、幂等键；失败最多 3 次指数退避（候选），报告并保留上次有效结果，不自动批准。离线设备开机后可补跑未完成周期，不能重复发布。

KCE-017 离线合成实现位于 `packages/kce_core/scheduler/` 与 `kce job run --kind lineage|evolution|wiki|weekly [--backfill-weeks N]`：采用 `runtime_root/.job-locks/<job_kind>.lock` 原子目录锁与 `scheduler.sqlite3`（WAL）记录执行与重试；仅对 `UNAVAILABLE` 做最多 3 次指数退避重试，安全/冲突错误首次即失败关闭并保留历史有效报告；不引入常驻守护进程，生产接入仍待 G2/G3 放行。

## 故障矩阵
| 故障 | 行为 |
|---|---|
| BM unavailable | 安全 Markdown reader 仅已审内容或返回 unavailable；不绕过权限 |
| 索引 stale | 校验 revision/hash，重建，不能把旧版本标最新 |
| Observatory unavailable | 记录缺失，排序不加热度，查询可用 |
| Composer unsupported | recommendation_only，清晰说明限制 |
| AWR unavailable | KCE 独立工作，不自建 task state |
| Git conflict | 停止发布，人工 resolve；保持有效版本 |
| 权限/安全异常 | fail closed，撤销与报告 |

## KCE-012 接入运维边界

KCE-012 的 stdio gateway 只能在受保护部署根使用：配置绝对路径固定，sidecar与配置同stem，例如 `deployment.yaml`/`deployment.harness.json`。先由受信流程准备知识根和批准状态；gateway不bootstrap、发布或建AWR任务。不允许模型改策略、配置、程序、正式知识、原始BM或运行reviewer。capture只写服务生成inbox文件，scope取固定策略约束；失败状态不明保留现场，禁止盲目重试。多Harness可有不同sidecar，共享同域受控知识；不同所有权域必须独立进程/身份/目录。移除MCP配置即可停用接入，不恢复撤回版本或删草稿。当前仅合成客户端验证，不是生产/Windows多身份/网络出口认证。

## KCE-007 审核运维与恢复边界

先由受信部署程序初始化批准策略/状态，再按 docs/13 设置身份及目录保护；不要将 reviewer 权限或启动器交给模型。审核者通过 Python -I 独立入口查看 principal/list、准备候选、人工检查精确 SHA 后 approve。候选/history 各有 `.gitignore` 内容 `*` 加换行，已有不同策略拒绝且不覆盖；原始草稿和旧正文默认不随普通 Git 暂存进入知识历史。批准元数据与正式正文的受控 Git 提交仍由人执行，本项目当前按用户要求不提交。

pending/quarantined、索引失败、撤权及移动失败先保持不可见，保存全部现场供核查。writer.lock 使用原子目录锁，不超时抢占；崩溃后应先停止相关写进程，核对 pending/文件/审核收据，再由管理员恢复，不能由模型自动删锁或恢复批准。删除失败已经持久墓碑：正文可能仍在原处，必须继续限制原始文件读取，并由受信运维显式处理残留；重复 delete 不承担物理清理重试。Git 历史及备份删除亦不在该入口范围。

BM runtime 使用私有 profile-v1；HOME/USERPROFILE/cwd/默认 ignore 与已验版本绑定。若 `.bmignore` 漂移、缺少已验依赖或存在链接，停止操作，保留配置，不自动覆盖或安装。knowledge body 的原始 SHA、冻结 draft 原始 SHA 和批准 LF SHA 分别校验，不能混用。文件 fsync 与原子命名操作已实现；尚未实测断电、网络文件系统或 Windows 目录持久性，不宣称灾备完成。加密备份/完整恢复留 KCE-013。
