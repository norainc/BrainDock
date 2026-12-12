# KCE-014 A08 none权限到实际隔离的关联补验

只读KCE-010已冻结APM源、原生锁和两目标生成物；先逐SHA核同一sql-review manifest/SKILL及锁。五个原样例保持draft/untested；本次不批准、不升级stable、不执行Skill正文或任何包脚本。APM不重新install/compile。

验收专用profile函数只接受精确`filesystem=none/network=false/database=none`，其他需求、额外字段和0冒充false都拒绝。该声明对应无网络、只读系统和只读控制面挂载、无知识/用户持久存储/数据库/凭据/另一域挂载、非root及capdropALL/no-new-privileges。不是通用执行器，也不承诺禁止内存计算或读取基础镜像/受控指令文件。

固定已存在镜像`sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a`，`--pull never`。只读旧APM生成物并建立逐字相同的全新受测副本，所有写拒绝探针只指向新副本，旧现场不挂入容器。仅新命名容器，退出后保留。trusted Python probe核同manifest、双目标正文SHA、draft仍APPROVAL_REQUIRED，并实际尝试写控制面文件/根/tmp、打开持久SQLite、访问另一域/模型原库、连接保留测试IP及切root。它是测试进程，不是LLM或获准Skill执行。

先负测profile拒绝升级，后独立静态评审、一次真实probe、主agent亲核及实际独评。保存容器状态、命令/配置映射、来源和所有失败；不删旧容器或文件、不挂Docker socket、不改全局配置。Docker原本未运行，已通过已安装CLI正常启动并核固定镜像；不拉新镜像。

只补具体draft/none声明到测试隔离配置及内核拒绝的关联，不把它当stable能力执行、真实Codex/Claude dispatcher、Windows多用户或完整A08/G1/G2。审批和真实执行条件保持未验。
