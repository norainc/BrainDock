# KCE-010 独立只读评审与主 agent 复核

日期：2026-12-01。实际执行环境：Codex 桌面主会话（继承模型，无法从工具核实具体模型名）；样例执行角色 gpt-6-luna / medium；独立 review-code gpt-6.1-sol / medium。无 Git 仓库，不伪造比较 commit。评审范围见 `2026-12-01-kce010-capabilities.md`；禁止写文件/AWR/凭据/联网/依赖安装，评审遵守。

## 评审发现与关闭证据

1. 必须修：`packages/kce_core/adapters/apm.py` 原只汇总 `deployed_file_hashes`，未核 `deployed_files`/`deployments`。额外 `.claude/settings.json` 部署行能被忽略。主 agent 添加 `test_unhashed_deployment_rows_and_mismatched_targets_refused`，与隐藏资源负测同时实证失败（`KCE-010-review-red.txt`），再校验三处集合、kind/scope/runtime/target、所有权/hash、受控目录行。当前实际原生 v4 lock 的20个文件复核通过。
2. 必须修：原递归忽略 `.git/` 导致已审 Skill 下 `.git/injected.md` 漏检。主 agent 同轮红测后，Registry 只排除权威根 `.git`，部署完整扫描所有隐藏文件，额外资源拒绝。两个原触发路径均由评审亲自复核关闭。
3. 必须修：复核发现 `local_deployed_files` 等其他原生顶层分支仍被忽略。主 agent 添加未知顶层/依赖分支负测，实证7个失败（`KCE-010-lock-branches-red.txt`），再使用已验字段允许列表，未支持分支统一拒绝。不会为这些分支重造分发器。

主 agent 另补无效 ID 结构化错误（`KCE-010-read-input-red.txt`）与 optional 不隐式加载（`KCE-010-optional-red.txt`），先失败再最小修复。必需依赖仍做状态/权限闭包；所有依赖构建时检查缺失/精确版本/环。测试生成器按实际版本生成frontmatter，避免版本冲突测试误命中frontmatter不一致。Windows junction 与 Linux symlink 均实测；初轮 Windows symlink 创建无权的skip仅保留为初轮事实，最终测试不跳过。

## 最终独立结论

review-code 最后亲跑 Registry 14 项、APM 8 项，全通过；亲审现存 APM 0.39.1 原生 v4 lock，20 文件通过。最后报告：“三项审计漏检均已关闭，未发现新增必须修问题。”评审不编辑项目、证据或 AWR。主 agent 仍负责完整 CI、实际客户端/容器结果和最终内容快照逐文件复核，不能把评审报告本身当产品验收。

结论限本轮组件代码；完整 A08、真实 Harness 执行、Windows 多身份、云出口、第三方恶意包、真实 Git 发布及 Claude 模型验收均未由此认证。源程序和审计树须受保护并静止；重复hash复核不是任意并发写者的隔离边界。
