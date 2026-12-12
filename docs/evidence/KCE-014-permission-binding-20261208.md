# KCE-014 A08声明与实际隔离关联

[设计](../superpowers/plans/2026-12-08-kce014-permission-binding.md)只补一份具体已分发draft/none包与测试隔离配置的关联。源/原生锁/双目标来自KCE-010；最终ZIP SHA bc68c3aa9245a48031aa842a21ad994e09d3f7899ddee5514248ff77bd4b4274，APM raw成员63043fc92d27bf56cd740dc29697f6280c75fc120a6c17e35cff9ff75bbe9d65逐字绑定当前；不信可变外部files映射。三层绑定Must修复，替换回执/伪造成员负测拒绝。原五样例未升级stable。

`kce014_permission_profile_checks.py`先在桩上权限升级失败，后严格none实现通过6个升级/type/extra负例及原输入不变；其他权限一律不支持，未建立通用执行器。

首次`kce014_permission_binding.py`[失败报告](KCE-014-permission-binding-20261208.json)保留。主具名inspect证实容器已停止exit1；使用源在first-source ZIP保留。只读官方Registry同根布局复现CONFLICT：capability name契约要求sql-review子目录。原child未记录phase，不能证明这是首轮唯一原因或推断部分OS检查已过。新副本层级修正、本机Registry接受且draft仍APPROVAL_REQUIRED；第二独立base/name/output，加不含原文路径的phase诊断，不覆盖旧现场。

第二次同命令[实际父13项/子19项](KCE-014-permission-binding-second-20261208.json)全通过。只挂新逐字副本，实际none配置有效：只读系统/控制面挂载、无其他域/知识/索引/凭据/DB/socket、UID10001/capdropALL/no-newprivileges/no-network；写副本/root/tmp、持久SQLite、外连保留测试IP及切root均拒绝。控制面正文可读且SHA精确一致作正对照，draft通过真实Registry仍不可加载。没有执行Skill正文或模型。

主[独立12项](KCE-014-permission-verified-20261208.json)重核43输入、7原文件和7副本/profile、实际双容器state、配置和完整probe_stdout；独立实际评审无Must。两个容器退出后保留，旧APM现场没有挂入。[second source ZIP](KCE-014-permission-second-source-20261208.zip) SHA `7bb6aa7fdfc45b7b9c647ed2b92af15a0d628880842bb3fed0a81716113a3346`。

实际环境：Docker Engine29.6.2/API1.55、Linux6.18.58.1-microsoft-standard-WSL2；固定镜像ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a，Python3.13.15、PyYAML6.0.4。仅启动已安装Desktop，不pull/安装/改全局配置。CLI与管道有界不保证失败容器自动结束，失败须具名inspect；本次两个状态均实际确认停止。

这不是获准stable或真实Harness消费/执行认证，不能只凭此判完整A08或G1/G2。原生APM16项分发/锁/回滚与手工文件事实原样引用，不重跑；真实客户端范围仍分别留验。
