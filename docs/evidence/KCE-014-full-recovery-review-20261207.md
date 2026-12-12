# KCE-014 当前全量选择性恢复独立 AI 复核

评审角色：Codex 独立 AI review，不是真人验收，不声称已核验底层评审模型身份。本次仅读取既有报告、源码、清单、公开合成文件及事件数据，计算摘要，并执行受控只读 Git 检查；仅新建本报告。未访问 independent-keys 目录或任何密钥，未重新解密、索引、调用 BM/模型/服务器或联网，未修改业务数据。

## 结论

未发现必须修或建议修。证据支持本次有限、同机、单域、选择性文件/事件恢复演练成功，不构成完整 A17/G2、第二硬件、Windows 多账号 ACL、真实断电、主 Git 历史恢复、长期备份运维或长期 RTO/RPO SLA 认证。

主报告 `KCE-014-full-recovery-20261207T111857Z.json` 的独立 SHA256 为 `415cd1db83fc82b7817d1ffd3ae0d72ef46e4c8b4879edb7a47622277cf41444`。21 项检查均为 boolean true，failed 为 0、failure 为 null；未仅凭这些布尔值形成以下结论。

## 输入、清单与密文

独立核对 manifest SHA 为 `1bd24657ead823e9bbac15098fd18135b08af7da1629b1fb3aa5ff4e6f05d77b`，stage 与既有 unsealed manifest 字节摘要相同，报告的完整 selected_file_sha256 与 manifest.files 相等。

逐项读取 2203 个文件在 stage、既有 unsealed、最终 restored 三处的实际字节，全部长度与 SHA 相同。其中 2000 项为知识 Markdown、200 项为能力文件、2 项为固定批准/审核控制文件、1 项为一致事件数据库；恢复控制文件仅映射到 audit/.knowledge，knowledge/.knowledge 不存在。候选缓存并未纳入选择性备份。

密文文件实际 SHA256 为 `36cab9988006b0fbc36d87d498660df45e5b831c75717611fd7ac5b91e27d47e`，与 sealed 回执一致。独立扫描确认 stage 完整文件集合恰为 2203 项加 manifest，既有 unsealed 完整集合恰为 2206 项，即上述 2203 项、snapshot manifest 及两个 Git bundle；两个解封 bundle 的实际 SHA 又分别与原 artifacts 文件相同。wrong-key 目标当前不存在。本复核未读取密钥，因而没有再次执行认证解密、错误密钥实验或精确密钥原文缺席检查；这些属于受摘要绑定的 driver 原次执行记录，不被误称为本复核重做的实验。

报告列出的 41 个源码/Schema/迁移/驱动摘要逐项重算，与当前文件一致。当前原知识控制区 3003 个文件的完整原始摘要集合与冻结输入相等；1000 个正式资产的报告 grant 标量表均对应当前 active 记录、整数 revision 1、相同 epoch、相同路径与正文 SHA，并与冻结 dataset 相等。

另独立按冻结 candidate.json 的 draft_sha256 检查全部 1000 个 inbox：源、stage 与 restored 字节均匹配，每篇 YAML status 均为 draft。源和 restored 的 100 个能力清单均为 draft、permissions 精确为 filesystem=none/network=false/database=none，且 SKILL.md 摘要匹配各清单。最终知识库存为 1000 wiki 与 1000 inbox。

## Git 与事件数据

未使用 shell、Git 全局配置、hooks、凭据或远端协议。只读命令使用报告中同一 Git 可执行文件，其字节 SHA 与报告一致；环境仅保留必要系统变量并设置 NOSYSTEM、GLOBAL=nul、file-only、无 prompt、无可选锁，命令再次禁用 hooks/fsmonitor/credential helper 与非 file 协议。

独立读取两套恢复裸仓的 HEAD、object format 与完整 ls-tree，并从 snapshot 明文字节重新构造 Git blob 对象摘要：

- knowledge：HEAD `d5554021d8a8c7d3afc7e8b0de523fb81f15e21a`；2001 个普通 blob，即 2000 篇知识文件加显式 `.gitattributes`，完整集合及全部对象摘要相等。
- capability：HEAD `32998139e8aab84f7d8a682f80786b5611bd744f`；201 个普通 blob，即 200 个能力文件加 `.gitattributes`，完整集合及全部对象摘要相等。

两套裸仓均再次通过只读 fsck；未 checkout，知识控制区不在合成 Git 工作库中。主报告原 23 个 Git 过程均 exit 0、root_reaped/pipe_eof/continue_allowed 为 true，timed_out 为 false，failure/lifecycle_error_type 为 null。记录的版本为 Git 2.55.0.windows.1；这些新合成提交不是主知识库的历史提交。

事件检查先确认两个库的 WAL 均为 0 字节，再使用 SQLite mode=ro&immutable=1 读取，不生成或修改事件 sidecar。两个库 integrity_check 均为 ok。当前演练库精确 102 行，恢复库精确 101 行；恢复行完整等于当前行排除唯一 `evt-current-recovery-002`，不是只比数量。冻结 seed 原始 SHA 匹配，100 行 seed 均完整存在于恢复库。

恢复库实际最新 occurred_at 为 `2026-12-07T11:19:31.445690+00:00`，对应实际 pre 事件 `evt-current-recovery-001`；incident 为 `2026-12-07T11:21:55.600932+00:00`。独立重算差值为 **144.155242 秒**。这是本次新 seed 演练窗口，未修改旧源事件库，也不代表生产持久化损失上界。

## BM、拒读与计时边界

1000 篇 public BM 逐篇读回断言及 2000 篇 reconcile 库存检查，依据受绑定 driver 的原次执行和原始报告；本复核没有重启 BM 重读或直接检查 BM 内部数据库。最终恢复字节已独立全量核对。

当前缺少 knowledge/.knowledge 策略；报告记录真实 adapter.read 已进入实际 grant 回调，回调构造恢复 Authority 时返回 UNAVAILABLE。此处证明未安装当前批准策略时拒绝输出，不声称随后成功运行了 Authority.lookup 或激活旧批准。旧策略/批准仅为 audit 数据。

报告 RTO 为 **235.2236056 秒**。独立查看已绑定源码，确认计时从 incident 后解封前开始，直到 BM 读回、事件/权限检查及源/目标最终摘要检查后取值。本复核未重演或重新计时该耗时，不能将报告的单次单调计时解释为长期 SLA、独立第二次测量或完整业务再激活时间。

独立密钥、明文私有 runtime 与备份现场不应进入源码归档。精确密钥/单篇原文未出现在密文的检查，也不是全面 secret scan 或 OS 权限认证。
