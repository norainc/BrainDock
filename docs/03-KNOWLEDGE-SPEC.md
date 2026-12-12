# 03 · 知识仓库规范

## 定义与目录
知识资产是用于阅读、引用、验证的事实、经验、观点与原则；不是可执行指令。按资产性质划分物理目录，通过元数据跨领域分类。

```text
personal-knowledge/
  inbox/                  # 候选资料及草稿，默认不参与正式检索
  memory/                 # L0 稳定、经确认的个人偏好/目标/边界
  sources/                # L1 资料索引、授权来源及引用
  wiki/                   # L3 结构化概念与专题，一级领域
    data-engineering/
    ai-engineering/
    software-engineering/
    infrastructure/
    product-design/
    visual-creation/
    business/
  experience/             # L4 案例、排障、最佳实践、反例
  principles/             # L5 方法论与决策原则
  archive/                # 弃用资料，默认排除
  attachments/            # 许可及敏感策略允许的附件
  templates/
  .knowledge/             # 稳定 taxonomy/schema/config，不含密钥
```

L2 项目背景、长效决策可作为 Wiki/experience 的 `project_refs` 链接；当前工作状态、handoff、任务依赖、checkpoint 由 AWR/项目仓库管理，不新增 sessions/projects 全量副本。L0–L5 是知识类型，不是处理顺序；ODS/DWD/DWS/ADS 仅作加工类比：来源→原子知识→专题→按需服务，禁止再复制一套物理目录。热/温/冷是派生属性，不建 hot 文件夹。

## 最小元数据（KCE 扩展）
使用 YAML frontmatter，稳定 `id`（UUID 或域内唯一 KB-*，P0 选定生成策略），标题、type、domain、topics、scope、sensitivity、status、confidence、revision、created_at、updated_at、summary、sources、related、project_refs。`scope` 表示来源归属，public 资料可存于个人或公司实例；不构成权限。`revision` 是每次正式内容修改的正整数；Git SHA/内容 hash 由索引计算。已发布、来源非空；ID 禁止复用。正式标题与正文必须有适用边界，经验必须包含验证或明确未验证。参见 `specs/knowledge.schema.json`；BM frontmatter 的冲突字段通过 G0 Adapter 处理，不直接改第三方内部结构。

## 类型、生命周期

G0 映射补充（ADR-013）：上述知识 `domain` 是主题分类，不是进程部署安全域；授权取可信配置 `domain_id`。BM 1.0.0 实测会添加 `permalink`；Adapter 对 canonical KCE 元数据校验，单独白名单保留已验证的 BM 字段（当前 `permalink`、`embed`），不直接把完整 BM frontmatter 送入禁止未知字段的 Schema。KCE `id` 与 BM `external_id`/permalink 分离。该映射尚未实现。

KCE-004 已实现 canonical 提取；KCE-005 草稿入口禁止调用者自定 permalink、强制 embed:false，不将 BM 字段作为授权依据。上段“尚未实现”为初始设计状态。

类型：memory、source、concept、research、experience、decision、principle、runbook。领域以受控 taxonomy 为主，topics 多值；新增领域需审核避免同义词泛滥。状态 `draft -> reviewed -> verified`，reviewed 允许正式检索但不表示事实验证；`deprecated` / `archived` 默认排除。已发布内容修改走新候选版本，原版本不被未审草稿覆盖；可信度 `unverified/supported/validated` 与状态分开。审查人记录证据与日期；AI 无权自称 verified。

## 关系
`derived_from`、`part_of`、`depends_on`、`validated_by`、`applied_in`、`contradicts`、`supersedes`、`implemented_by`；记录目标稳定 ID、可选 revision 及关系类型；Obsidian wiki links 提供人工导航。外部 URL 不等于真实性，记录作者、日期、获取日、版本及许可。允许缺失但标记待核验。

## 发布规则
审核阶段执行归属、敏感、重复、来源、冲突与版本检查。公司来源的经验不可因脱敏自动成为个人知识。原始内容尽量存合法链接和摘要。审核批准后原子写文件、更新 revision，立即失效旧索引/缓存，再 Git 提交；中途失败标记 pending_index 并禁止旧内容冒充最新内容。重复 ID、路径穿越、symlink 越界均拒绝。重大撤权/删除先撤销访问，再清除派生副本；Git 历史中误入秘密需按安全流程处理。

## KCE-007 受控发布子集（ADR-030）

`.knowledge/review-policy.json` 固定域内 OS 审核身份指纹；`.knowledge/publications.json` 保存当前批准版本、raw SHA、access_epoch、来源快照与审核收据。两者属于 Knowledge Git 权威；索引、事件数据库和正文自报 status 均不赋予批准。内部 bootstrap 仅由可信部署程序调用，不向模型提供初始化、角色或 reviewer 参数。

贡献者仅向 inbox 新建 draft。审核者 `prepare` 将原始草稿冻结至受控候选目录，给新正式资产生成 `KB-<uuidhex>`；draft ID 与正式 asset ID 分开。更新必须指定已登记 asset ID、旧 revision 和 checksum。候选先经过固定 BM 公开索引规范化，再固定 UTF-8/LF 字节与 SHA。人必须查看返回 candidate_vault 内的精确候选及来源，才能提供 candidate ID/SHA 批准；程序不替代语义、许可或敏感性审核。

批准顺序为 CAS → 持久化 pending_index/新 epoch → 保留旧正文 → create-only 安装新正文 → BM 公开 index/read 实际一致 → 二次 CAS 激活。失败保持 pending/quarantined；晚到索引不能覆盖撤回。旧正文移入 history 后再次核对实际 preimage，目标竞争不覆盖。删除先写墓碑撤权，再移正文；移动失败仍撤权并保留现场。ID 不复用。

正式读取通过 `PublicationAuthority.lookup` 与 `KnowledgeAdapter.read`，核对批准、实际文件、BM 实际正文和来源依赖；可选事件采集结束后再作最后一次复核。最后一次成功复核为读取线性化点；撤回后开始或在该点前恢复的读取拒绝，已经交付的内容无法追回。`status` 的 readable/validity 是即时派生结果，外部编辑不会自动获得新批准。详见 [实测及限制](evidence/KCE-007.md)。
