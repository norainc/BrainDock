# 04 · 能力仓库规范

## 定义
能力是带目标、输入/输出、依赖、权限、成本、测试与版本的可复用过程资产。知识是权威解释与证据，能力是执行方法。Skill 可携带必要的静态资源，但大段专业知识用稳定 ID 引用；运行时需固定可复现版本或明确允许最新审核版本。指令文件是潜在执行内容，必须审查。

| 层 | 类型 | 示例 |
|---|---|---|
| C1 Primitives | prompt/rule/template/schema | SQL review 输出模板 |
| C2 Tools | MCP/CLI/script | SQL parser（只读） |
| C3 Skills | task instruction + resources | SQL review |
| C4 Workflows | ordered steps / dependency graph | 调研→评估→入库 |
| C5 Agents | role + skills/tools + policy | data engineer |

Hooks 和 Eval/Policy 是贯穿层次的资产，不构成另一运行时。Agent 组合不要求每层齐备。

```text
personal-agent-kit/
  skills/<domain>/<name>/SKILL.md
  tools/  workflows/  agents/  prompts/  rules/  templates/
  registry/  composer/  policies/  profiles/  adapters/
  evals/  vendor/  apm.yml  apm.lock.yaml  README.md
```

目录是 KCE 逻辑约定，不是 APM 原生包布局；G0 确定 APM 实际包目录、部署路径与锁文件格式，适配生成而不自行伪造锁文件。APM compile 可能覆盖指令入口，先用临时目录验证并保留 AGENTS.md 的所有权。能力 ID 全局稳定（如 `skill.sql-review`），SemVer，`manifest` 与 `SKILL.md` 声明一致。`specs/capability.schema.json` 为 KCE 自定义 schema，不是 APM schema。

## 渐进披露与注册
C0 Manifest: 简述、triggers、domain、输入输出、版本、来源、依赖、权限、估算成本、兼容性；C1 指令；C2 资源/工具 schema/脚本。Registry 通过 Git commit + content hash 编译出轻量目录，不把所有正文注入 Harness。依赖形成 DAG；环、版本冲突、权限越界、缺失依赖不允许激活；可选依赖按需。

## 发布与评估
`draft -> reviewed -> tested -> stable -> deprecated`。固定外部依赖 commit/version 和内容哈希，记录来源/许可证，禁止下载后自动执行。第三方包保留 provenance 和修改记录；能力 manifest 声明权限不等于 enforce，实际由沙箱/代理/客户端控制。每项 stable 能力至少一条正向与一条失败/拒绝测试；有高风险动作必须额外授权。APM 安装前 dry-run/审核（实际命令 G0），发布记录生成目录和版本，回滚到先前锁文件。

## P0 最小能力
`knowledge-search`、`knowledge-capture`、`knowledge-review`、`capability-discovery`（调用 Composer）、`sql-review`（合成 demo）。后续 `knowledge-distill/link/refresh/promote`、`capability-review`。AWR handoff 能力仅适配官方接口，不另建任务存储。

## KCE-010 已实现的合成只读范围

`capability.yaml` 的 name 使用与 Skill 目录及 frontmatter 相同的 slug；展示标题放正文。版本为严格 SemVer，依赖用 `id@精确版本`，无范围解析器；由 APM 管外部依赖解析。新增必需 `license`（非空许可声明）、`content_sha256`（同目录 SKILL.md 原始字节 SHA256）、`resources`（资源相对路径到 SHA256）。`source_ref` 保留非空来源声明；这些字段不能自行证明许可证、审核或执行授权。清单拒绝未知字段及重复键/ID，当前 Registry 仅支持 kind=skill。

`capability_snapshot(root)` 忽略权威根 `.git/` 元数据，但包括 Skill 内隐藏文件；`build_registry(root, domain_id=..., expected_snapshot=...)` 只读校验全部内容。可信部署者必须从受保护的 Capability Git/已审源提供固定根和快照，不能让模型选择根、域、hash 或改写源。当前无 Git 仓库，证据明确为 `content-snapshot-not-git-commit`，不伪造 commit；来源路径/正文 hash 并非真实 Git 发布认证。

`catalog()` 只返回清单副本，不包含正文；含 draft 状态供检查，不能当可执行推荐。`read_skill(id, version, allowed_permissions=...)` 仅允许 stable 且必需依赖均 stable、权限闭包不超可信策略；存在的 optional 依赖仍校验版本和环，但不隐式加载。每次输出前后复核完整快照；变更、缺失或损坏失败关闭，重新审核再编译，无旧缓存回退。返回正文不执行 Skill，也不加载依赖正文。Composer/实际 Harness 特征/预算另在 KCE-011/012；不宣称声明权限可替代 OS/代理控制。

五个 `examples/skills` 均为合成 draft、权限全关、兼容 untested；knowledge-review 只交人工清单，不能调用 reviewer 发布。每文件≤1MiB、最多10000文件；链接/junction拒绝。源和其父目录必须由部署者保护：重复快照核验不是抵御同身份任意并发改写的 OS 安全边界。见 ADR-033 和 [本轮证据](evidence/KCE-010.md)。
