# KCE-014 当前全量合成资产恢复

2026-12-07实际演练完成，21项检查通过；[原始报告](KCE-014-full-recovery-20261207T111857Z.json)SHA `415cd1db83fc82b7817d1ffd3ae0d72ef46e4c8b4879edb7a47622277cf41444`。[主agent独立核验](KCE-014-full-recovery-verified-20261207.json)重新比较三处文件、密文、源码、Git生命周期及RPO；[独立AI复核](KCE-014-full-recovery-review-20261207.md)SHA `f12f4a93e0281c0b7b19a4aeb3a53c658d3d3bb0419b842cb149d09f932851a5`，未读取密钥或重跑已成功恢复。

## 冻结范围与实际结果

- 当前原基准正式1,000篇及inbox草稿1,000篇、100个Schema有效draft能力共200文件。先只读校验2,000篇Schema/ID唯一性；owned read_scope内逐1,000个实时grant核ID/revision/checksum/epoch及正文，整个正式dataset、控制区、100条seed原始SHA与冻结值一致。
- 官方snapshot为2,203文件：2,000篇知识、200能力文件、固定2个批准审计控制文件和一致性事件DB。candidate staging、原BM索引等派生现场不在选择集合，留在原处；不是全目录归档。
- 只在新`runtime/kce013/kce014-current-full-20261207T111857Z`创建两套合成Git，逐命令example.invalid身份、禁全局配置/hooks/非file协议。原基准与项目根仍非Git；这两个新commit是演练版本，不冒充主Knowledge/Capability Git历史。密封加入两bundle和manifest，共2,206文件；bare恢复不checkout，23条Git命令生命周期完整，两个HEAD和全部blob hash均一致。
- 使用现有cryptography50.0.2/AES-256-GCM；独立32字节密钥不在输入或备份目录，错误密钥先拒绝且不落明文。原始/规范LF/Git版本分别记录。密文不含精确key及整篇样本文字的检查不等于全面secret scan；Windows key文件不据此宣称多用户ACL已验。私有key/runtime不得纳入源码归档。
- 恢复后全部2,203文件在暂存、认证解封与最终位置逐SHA一致，两个旧控制只在`audit/.knowledge`，Knowledge根没有当前策略。真实`KnowledgeAdapter.read()`进入回调，真实Authority构造因缺当前策略拒绝；不是调用假grant，也不宣称Authority.lookup已执行。旧批准不激活。
- 公开BM新profile官方索引协调保留2,000篇库存；实际逐篇读取全部1,000篇正式笔记，内容SHA一致。100能力仍draft、权限none，未执行/审批。原源库完整树与代码终检不变。

## 本次RTO/RPO

RTO **235.2236056秒**，从incident后解封开始，到隔离恢复、bare Git/所有blob、事件库、能力、正式1,000篇读回及源/目标终检结束；不含备份准备时间。

RPO **144.155242秒**，新同域演练事件库先复制100条冻结seed，再真实追加backup前marker；备份后真实追加post marker。源库102行、恢复库101行，所有保留行精确相同，唯一丢失`evt-current-recovery-002`。时间由恢复库实际最新事件到本次incident计算。源保留，没有物理断电、删除生产数据或长期备份服务认证。

这补齐了当前1,000正式批准规模下的本机数据恢复及新事件窗口记录。第二硬件同文件冲突、设备离线/同步窗口、真实公司条件、密钥托管、安全擦除及完整A17/G1/G2仍未验；此前失败和旧RTO/RPO均保留，不用本次值改写历史或长期SLA。
