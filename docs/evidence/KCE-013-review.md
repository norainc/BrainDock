# KCE-013 独立只读评审

2026-12-01，Asia/Shanghai。执行环境Codex；评审角色gpt-6.1-sol/medium。主agent实际底层模型ID不能独立核验，记为当前会话继承，不冒用评审模型。

范围：packages/kce_core/recovery.py、tests/test_recovery.py、实施计划及既有PublicationAuthority/EventStore/deployment契约。评审未编辑项目文件。初次独立运行14项通过，不等于无缺陷；另用临时合成夹具复现以下问题。

| 发现 | 触发与处理 | 结果 |
|---|---|---|
| 必须修：恢复目标被篡改仍写成功收据 | 写note后改目标正文，源快照未变；原实现只复查源。补完整目标树/实际字节终检 | 主agent红测后修，独立复核关闭 |
| 必须修：总预算先全量读取再判定 | 合法文件数乘8MiB可能远超128MiB；改逐文件累计越限停止 | 有效红测4次读取vs预期1次；修后关闭 |
| 必须修：绝对路径的..掩盖源根嵌套 | alias-parent/../vault/nested-cap被当独立根；改检查链接后resolve再判根关系 | 红测后修，独立复核关闭 |
| 建议：目录扫描无界 | manifest上限未约束额外树；新增节点/深度限制 | 独立复核关闭 |
| 建议：实测快照年龄与离线措辞 | 年龄原在脚本末尾计算；撤权原在PATH恢复后检查 | 改restore前记录，撤权也在空PATH期间；最终新证据12项通过 |

主agent亲核红绿日志：runtime/kce013-review-red.txt、runtime/kce013-review-green.txt。早期预算测试将FILE_LIMIT改小，导致读取本身先拒绝，不能证明总预算早停；已纠正为只缩小TOTAL_LIMIT并保留有效失败。最初recovery模块缺失只证明组件尚无，未冒充各安全行为红测。SQLite检查生成sidecar的首次正向失败保留kce013-first.txt，后改immutable独立快照检查；恢复过程中新增额外文件的有效红绿另存kce013-race-red/green.txt。

最终独立复核亲跑17/17、exit0，三个必须修及扫描建议均关闭。主agent另亲跑完整CI200、最终真实BM12检查，见KCE-013.md。未验加密/密钥、真实Git冲突、双设备ACL、断电、真实资料和完整灾备；评审通过不能将这些项变成Pass。
