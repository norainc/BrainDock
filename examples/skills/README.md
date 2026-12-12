# KCE-010 能力样例

本目录含五个本地编写的合成 draft Skill。它们是静态样例，不代表技能已执行、已测试、已兼容、已审核或已获授权。所有权限均为 filesystem: none、network: false、database: none；无脚本、Hooks 或依赖。

每个 `capability.yaml` 的 `content_sha256` 是同目录 `SKILL.md` 原始 UTF-8 字节的 SHA-256。cost 中的指令 token 和工具调用数均为估算，不构成 Token 节省承诺。三种兼容性均为 `untested`。

## 样例范围

| 目录 | 目的 | 正向案例 | 拒绝/停止案例 |
| --- | --- | --- | --- |
| `sql-review` | 静态审阅用户提供的 SQL | 输入 SQL 与引擎后给出问题和人工验证步骤 | 不连接数据库、不执行 SQL；缺少关键语义时说明假设或缺项 |
| `knowledge-search` | 整理知识检索请求和结果核查 | 用户问题明确且环境提供获授权的检索结果时整理来源与状态 | 当前无对外 search CLI/MCP；无入口时返回未支持，未审/过期内容不作依据 |
| `knowledge-capture` | 生成待审核知识草稿建议 | 用户提供事实、来源、范围和有效期后整理草稿 | 当前无对外写入入口；无入口时返回未支持，不写文件或数据库 |
| `knowledge-review` | 整理人工审核清单 | 有草稿和来源时列出可追溯性、时效及冲突检查项 | 不调用 reviewer，不批准或发布；缺证据、权限不明时暂停判断 |
| `capability-discovery` | 静态整理能力目录筛选条件 | 对用户提供的目录清单按状态、权限、依赖筛选 | Composer 尚未实现；无目录结果时返回未支持，draft/untested 不作为可执行能力 |

## 手工复核

1. 阅读每份 `SKILL.md`，确认输入、输出、步骤及失败处理与目录用途一致。
2. 检查 manifest：ID 与目录名匹配、版本为 `0.1.0`、状态为 `draft`、依赖为空、权限关闭、兼容性为 `untested`。
3. 核对 `content_sha256` 是否等于对应 `SKILL.md` 文件原始字节的 SHA-256；编辑 Skill 后必须同步更新哈希。
4. 逐一确认无入口时明确返回未支持；审核和发布仍由有权限的人完成。
5. 不将样例视为执行、授权或兼容性证据。

## 许可

本目录样例按 MIT License 授权，完整文本见 [LICENSE](LICENSE)。