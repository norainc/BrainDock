# KCE-010 能力清单、Registry 与 APM 验证计划

**目标：**完成 KCE-010（依赖 KCE-001–004，F07/A08 组件），不把组件交付当完整 A08/G1 认证。
**架构：**Capability Git 仍是权威。当前根目录无 Git，使用明确标记 content-snapshot 的 SHA256 输入绑定，禁止伪造 commit。Registry 仅校验和编译轻量目录，正文读取重复核验源快照；不激活或执行能力。APM 0.39.1 原生安装、冻结、回滚；KCE 只读审计 lock/生成文件。Composer 在 KCE-011。
**技术：**已审 Python 3.13 / PyYAML / jsonschema / APM 0.39.1，无新增依赖。

## 约束及验收
- 原能力 Schema 增加必需 license、content_sha256（SKILL.md 字节）、resources（相对路径到 SHA256），依赖格式 id@精确SemVer；source_ref 是来源声明而非授权。
- C0 清单和 C1 frontmatter name/version 一致；既有 sql-review 示例同步。所有示例仍 draft，compatibility=untested，不自授 stable。
- 不从内容获取身份或权限；可信调用者固定 domain、root、snapshot hash。权限只作选择拒绝，不声称 OS enforce。Registry 不返回未批准可执行句柄，不自动发布或安装。
- APM 原生锁 v4、固定 CLI；对 scratch 合成源 dry-run/install/frozen、漂移拒绝、手工文件冲突、缺依赖、v2/旧锁回滚做实际验证。保留原生 lock 字节，不手造。
- 实际 Codex 发现只做合成 no-tools smoke；Claude 模型按 ADR-019 后置。无网络非 root 夹具另测声明与实际文件/网络边界，不冒充完整 Harness 安全认证。
- 不初始化 Git、不提交/推送/部署、不新装包、不用真实资料，不自动删除数据。

## 实施顺序
- [ ] 清单/Registry 负测：未知字段、重复ID/键、缺依赖/环/版本冲突、越域/越权、路径/链接、正文/资源/清单漂移、缺来源/hash。先运行观察失败。
- [ ] `packages/kce_core/capabilities.py`：`capability_snapshot(root)`、`build_registry(root, domain_id, expected_snapshot)`；只读目录、`catalog()`、`read_skill(id, version, allowed_permissions)`。返回副本，读取前后重复核验完整快照。无发布/执行入口。
- [ ] `specs/capability.schema.json`、`examples/skills` 同步；新增五个最小 draft Skills 和来源/许可清单。不含可执行脚本/Hooks，缺产品入口明确不执行。
- [ ] APM 只读部署校验及负测；只识别本轮已验 v4/0.39.1/Claude/Codex 路径，明确忽略目录行但核验所有文件行，未知内容拒绝。
- [ ] `docs/evidence/kce010_apm.py`：新 scratch、原生锁生成、记录每步实际写入集及 hash；保留冲突与失败。复现本轮独立证据，不重跑历史阶段脚本。
- [ ] CI、APM/客户端/OS 合成试验；独立只读 review-code；主agent修复复核。
- [ ] 同步 docs/04/11/15/19/21、README、KCE-010 报告、回滚/限制；AWR 快照绑定、checkpoint/完成/end session。工作记录追加并核对。
- [ ] 按连续授权核实 KCE-011，就同一项目创建并确认新会话，随后停止业务写入。
