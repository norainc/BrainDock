# KCE-013 续验：本地合成Git冲突、加密与隔离恢复

2026-12-01，Asia/Shanghai。依赖KCE-005/007/010；对应A17的本地合成实施范围。Git冲突、标准加密、独立密钥、隔离恢复、事件与真实新索引及实际Linux身份权限均已取得回执；最终任务状态以AWR绑定和主agent最终亲核为准。这里不宣称真实第二硬件、Windows多账号或完整产品门禁通过。

## 范围澄清

用户“暂不提交”限制根项目/真实库的项目提交，不能扩大为禁止路线图内的新合成Git。已读取continuation末尾更正，使用原生AWR无claim resume、unblock、claim及checkpoint恢复，未直接改ledger状态。初轮部分报告、误阻塞及其源归档保留；[初轮记录](KCE-013.md)不覆盖成完整通过。根项目仍未Git初始化，无产品源码提交/推送/部署、凭据读取、跨域、真实资料或新第三方安装。

## 已实际执行

| 范围 | 实际结果 | 原始证据 |
|---|---|---|
| Windows本地Git双clone与1k笔记灾备 | 16检查，failed0；真实unmerged stages、双方正文/commit保留，dirty拒绝协调；原生bundle损坏拒绝、Knowledge/Capability bare恢复及fsck/HEAD核对 | [原生演练](KCE-013-disaster-second.json) |
| 最终AEAD库重新封存冻结输入 | 1,206文件，5检查failed0；重新封存和解封逐hash一致，实际密文SHA正确，无当前密钥/测试正文原文 | [最终封存](KCE-013-seal-final.json) |
| Schema有效能力恢复 | 100个draft Skill、200个定义文件及一个Git bundle；Catalog、权限/版本、源快照和Git HEAD一致，6检查failed0，无执行 | [有效能力复验](KCE-013-capability-recovery.json) |
| Linux非root/独立密钥恢复 | 21检查failed0；UID10002无原始源挂载恢复1k、事件/收据/索引检查；UID10003同密钥卷只读仍实际EACCES | [最终OS回执](KCE-013-os-second.json) |
| 最终离线CI | 214项、exit0、input_unchanged=true，42.646秒 | [最终CI](KCE-013-tests-final-all.json) |
| 独立只读评审 | 12加密+17恢复+24BM定向，共53项亲跑通过；新增必须修均关闭 | [评审续记](KCE-013-review-final.md) |
| 主agent最终亲核 | 20项failed0；当前源码、原始受信manifest/完整payload/密文/bundle、原seed撤权、实际恢复正文与事件均核对 | [最终绑定](KCE-013-final-delivery-verified.json) |

加密依赖为已安装的cryptography50.0.2，Windows/Linux各121个RECORD文件hash一致；G0源锁、许可和固定API出处见[核查](KCE-013-crypto-audit.json)。AES-256-GCM、随机12字节nonce、完整tag、版本+domain AAD；备份外独立随机256位合成密钥，不纳入源码/证据归档。参数和边界见ADR-037及docs/20。

原生1k演练为1条实际批准知识加999条未批准draft，不能称1000条人审知识。首次能力部分为100个惰性文件夹，不作为有效Registry证明；另用完整Schema的100个draft补验Catalog恢复。所有内容合成，不调用模型、不自动发布或执行Skill，未重做APM分发认证。

## Git冲突与恢复步骤

1. 新runtime/kce013合成知识根先规范化并受信测试批准，LF原文固定；只显式add正式文件和策略/批准收据，inbox忽略，不add所有文件。单条命令-c身份为KCE-Synthetic-Test/kce@example.invalid，不配置真实项目或全局身份。
2. 本地bare文件remote克隆A/B；双方各提交同一行不同修改，B从A取回后原生merge返回1，保留三阶段冲突、双方内容与两个commit。没有自动resolve/reset/stash/force；冲突根的reconcile拒绝且未调用index，已改字节不能沿旧批准读。
3. 在干净原始根仅增加双方分支引用，原生bundle保留base/A/B，另保存冲突现场。Git bundle不保存未提交工作树，不能代替冲突现场或完整备份。同步源最终撤权形成未提交策略变化属预期，未自动回滚或提交。
4. SQLite一致backup与显式知识/能力快照、两个Git bundle封存。恢复只使用密文与独立key到新目录；Git只恢复bare并fsck/核HEAD/blob，不checkout可能含旧批准的工作区。旧批准仅audit收据，原撤权不变，模型无原始Vault/BM/Git或reviewer。
5. BM1.0.0官方project index在新profile重建1000笔记，原文hash/ID保持；缺失索引/未审/撤权失败关闭。离线本机授权读与拒绝另有[12项真实接口证据](KCE-013-live-final.json)，不能感知离线期间另一设备撤权。

## RTO/RPO与真实边界

原生演练：从解封开始至Git/快照/事件恢复及全新BM索引实际读回，RTO142.9317843秒。RPO70.610804秒为首条已备份事件时间至模拟故障时间的实际窗口；备份后新事件1条没有恢复，损失明确记录，不把丢失说成零。24h/60min只作为设计候选比较，此次小于候选不能证明长周期恢复保证。记录真实执行环境/版本/源码hash于最终亲核文件。

OS演练复用固定镜像sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a，原始知识/另一域不挂载。独立密钥卷0700 owner10002，文件0600；可信准备仅CHOWN，业务UID10002/模型UID10003均无capabilities、只读系统、无网络和Docker socket。模型同卷只读实际EACCES已验；非root管理员解封、隔离恢复、事件核验、全新1k索引并读回耗时428.852716688秒。容器限1CPU/1GiB、与原生演练同一宿主，不能将两个计时平均或当独立硬件基准。这里只认证Linux内核身份/挂载，不是Windows多账号、真实第二台硬件或企业ACL认证。

本轮满足AWR所列三项的本地合成范围：双设备实例冲突保双方且同步/批准拒绝；分域标准加密/独立key及一致事件备份、隔离Git/收据/索引恢复；版本/hash、实际身份权限、RTO/RPO及先行负测均有证据。没有真实远端服务供应商/第二硬件认证，故不称完整真实设备灾备或A17全环境通过。该产品门禁缺口保留到KCE-014真实基线矩阵，不能用013完成释放G1/G2或降低A06/A12要求。

## 保留失败与修复

- 初轮recovery模块缺失只表示组件尚无；SQLite sidecar、恢复中额外文件、目标篡改、预算早停、根路径..别名等实证失败均在初轮记录保留。
- Git灾备首次因未忽略inbox，在干净检查时停止；没有绕过门禁，在新夹具加明确ignore后再做。
- 新增加密模块先缺失，随后独立评审与主agent红测修复解封额外文件、密文写后篡改、密钥写时轮换；OS脚本路径词法绕界和灾备负例遗漏键也已修复。不能把最初8项通过当作充分覆盖。
- OS初轮外层等待240秒超时，原容器继续运行并被接日志；其官方BM索引最终返回UNAVAILABLE，未完成整链。底层异常已由Adapter脱敏，90秒等待是定位推断，不能追溯声称唯一根因。为大型受信恢复索引增加1–900秒整数预算，恢复驱动用600、外层900；默认与普通查询/读写仍90，模型无透传。这不改善或豁免A06检索指标。原失败文件和目录/密钥卷保留。

尚不认证：真实第二硬件/远端服务供应商、Windows多用户ACL、断电/fsync/存储损坏全形态、长期定时备份/密钥托管、安全擦除、全面秘密扫描、企业真实数据或G1/G2整体。回退停用内部加密/恢复入口；保留源、密文、独立密钥、冲突和失败现场，不覆盖原目录、不激活旧批准、不自动删除。
