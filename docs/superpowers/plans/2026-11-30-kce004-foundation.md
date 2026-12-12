# KCE-004 基础配置与校验实施计划

> 执行方式：沿用已批准产品设计。主 agent 负责权限、域配置与校验逻辑；独立 review-code 只读评审。按用户要求暂不 Git 提交；不为执行本计划修改全局配置或安装新依赖。

**目标：** 单 Python 包可在源码目录离线运行，拒绝非法知识元数据、路径、域配置与未授权模型出口；不创建知识发布服务或网络服务。

**架构：** `packages/kce_core` 为单包，Schema 继续由 `specs/` 维护。配置由受信本地 CLI 加载，调用者不能从知识正文授予角色/域/网络权限。文件只在只读校验时访问；初始化与真实发布留给后续任务。G0 PoC 不进入产品依赖。

**技术栈：** Python 3.13；已有隔离环境的 jsonschema 4.26.0、PyYAML 6.0.4；标准库 unittest。测试不调用模型、联网或运行第三方 hooks。

## 全局约束

- 任务依赖：G0 限定放行及 AWR KCE-001–003 前置核验；验收 A01/A10 的基础子项，不声称完整安全通过。
- 三权威源不变；不引入任务系统、正文索引、Web UI、向量库或新守护进程。
- 模型出口默认拒绝；Composer 默认 recommendation_only，未验证模式拒绝启用。
- 角色来自受信上下文，不接受 Markdown 中的角色/策略字段；真实库接入、发布和撤权仍须后续实现后验收。
- 暂无 Git 提交身份且用户选择暂不提交，保持本地文件及输入快照证据，不编造提交 SHA。
- 当前只支持源码 checkout 运行；wheel/安装分发和许可证打包不在 KCE-004 宣称完成。

## 文件与接口

| 文件 | 职责与接口 |
|---|---|
| `pyproject.toml` | 包名、Python/依赖固定、本地 CLI 入口，不自动安装 |
| `packages/kce_core/__init__.py` | 版本 |
| `packages/kce_core/errors.py` | `KCEError(code, message)`，稳定错误码/退出码 |
| `packages/kce_core/validation.py` | `validate_knowledge(metadata) -> dict`、`validate_agent_draft(metadata) -> dict`、`validate_publication(metadata, *, actor, reviewer_id) -> dict`、`validate_knowledge_files(paths) -> list[dict]` |
| `packages/kce_core/deployment.py` | `load_deployment(path) -> Deployment`、`resolve_within(root, relative) -> Path`、`validate_isolation(deployments) -> None`；`Deployment.assert_provider_allowed(provider)` |
| `packages/kce_core/cli.py`、`__main__.py` | `doctor --config PATH` 与 `kb validate --file PATH` 的离线 JSON 输出；不写用户数据 |
| `specs/deployment.schema.json` | KCE 自定义配置 Schema，兼容既有 deployment 示例，额外策略字段显式声明 |
| `tests/test_foundation.py` | 真实 Schema、临时目录、CLI/权限拒绝测试，不镜像实现 |
| `docs/evidence/KCE-004.md` | 变更、命令、实际通过/未测、安全限制及回滚 |

## 任务 1：先固定可失败的行为

创建标准库 unittest：加载完整合成知识示例并增加 BM 已验证字段；校验返回 canonical 字段、输入不被修改。以下用例先执行并看到缺失产品模块导致失败，再编写实现。

```python
def test_boolean_revision_rejected(self):
    note = self.valid_note()
    note["revision"] = True
    with self.assertRaises(KCEError) as result:
        validate_knowledge(note)
    self.assertEqual(result.exception.code, "INVALID_ARGUMENT")
```

拒绝矩阵必须覆盖：未知 metadata、非法日期、bool/float revision、空发布来源、缺 reviewer、贡献者发布、伪造 role 字段、重复 ID；BM permalink/embed 的类型错误仍拒绝。日期使用 FormatChecker，不依赖 Schema 声明自动生效。

配置/路径覆盖：合法两个合成域、根重叠、同 ID、根逃逸、相对 `..`、绝对/Windows drive 路径、symlink/junction 越界、重复 YAML key、默认拒绝策略被关闭、未准入 provider、未知 Composer 模式。

命令：在项目根以 `PYTHONPATH=packages` 执行 `runtime/g0/venv/Scripts/python.exe -m unittest discover -s tests -p test_foundation.py -v`。负阶段必须因目标模块未实现失败，不把拼写错误当作有效负测。

## 任务 2：实现最小校验核心

1. 统一错误码与 CLI 退出码，消息不含原文/密钥/完整配置。
2. 读取根 `specs/knowledge.schema.json`，只剥离 ADR-013 白名单 BM 字段；严格类型/日期并保持 canonical 数据。
3. draft 入口只准 draft 且有来源；发布校验只准可信 reviewer/admin、非空 reviewer 与来源。不建立模型可选 reviewer 参数的 MCP 接口。
4. 读取一组 Markdown 的 frontmatter，拒绝重复 ID；仅校验，不重写文件。
5. 重跑知识用例，确认拒绝和合法数据均实际通过。

## 任务 3：可信域配置与路径

1. Schema 兼容 `examples/deployment.yaml`，未知字段拒绝；网络 default_deny 和人审发布是硬值。
2. 安全 YAML loader 拒绝重复键。配置三个根只能在配置所属域根内、互不重叠；多域配置不能共享或嵌套域根。
3. `resolve_within` 拒绝路径穿越、drive/绝对地址、越界链接；不把字符串前缀当目录归属。
4. provider 必须显式在准入列表；单独布尔“开网络”不能授权云出口。未实测 Composer 模式不启用。
5. 重跑配置/路径用例。这里只证明本地校验，OS 权限/全执行链仍由部署集成测试负责。

## 任务 4：CLI、证据与评审

1. 实现只读 doctor/validate，输出 docs/15 的统一响应与退出码。命令缺参或数据错误退出 2，权限拒绝 3，重复 ID 冲突 4；不可读依赖/文件按可用性错误处理。
2. CLI 子进程用真实临时夹具验证退出码和无写入；不只测试 helper 函数。
3. 全部 unittest、源码语法、示例校验、文档链接通过后，保存日志及内容快照。独立评审必须修问题由主 agent 修复复核。
4. 更新 docs/15/21 与 AWR 验收映射；未覆盖的实际凭证、并发撤权、生产模型出口均列 Not tested，不将 A01/A10 整项标 Pass。

完成后再接 KCE-005/006；不在本任务提前建立 BM 产品 Adapter、事件 DB 或发布工作流。
