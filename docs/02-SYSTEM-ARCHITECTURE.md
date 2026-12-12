# 02 · 总体架构

```mermaid
flowchart TB
 H[Claude Code / Codex / DeepSeek Harness] --> A[Harness Adapter: MCP / CLI]
 A --> R[Knowledge Router]
 A --> C[Capability Composer]
 R --> B[Basic Memory Adapter]
 R --> I[Local derived index / heat]
 B --> K[(Knowledge Git: Markdown)]
 O[Obsidian] <--> K
 C --> G[Capability Registry]
 G --> P[(Capability Git: definitions)]
 APM[APM install and lock] --> P
 APM --> H
 R -. events .-> E[Observatory SQLite]
 C -. events .-> E
 E --> J[Daily / Weekly Jobs]
 J --> D[Review proposals / PR]
 D --> K
 D --> P
 H <--> W[AWR: Work State]
```

## 在线/离线边界
在线：鉴权、检索候选、排序、读取、能力发现与选择、预算、事件轻量写入；不得在请求路径自动重新编译全 Wiki 或调用额外模型。离线：日聚合、热度更新、增量 Wiki 草稿、每周血缘和技能演进；任务幂等，失败可重试。发布、删除与权限撤销使缓存和索引立即失效，不能等周任务。

## 权威源
| 资产 | 权威 | 派生 |
|---|---|---|
| 知识、已审核状态及来源 | Knowledge Git Markdown | BM 索引、摘要视图、热度缓存 |
| 能力、版本、测试与依赖 | Capability Git / APM 锁文件 | Registry、Harness 生成文件 |
| 程序、Schema、迁移、策略模板 | Infrastructure Git（本项目） | 安装包 |
| 事件及聚合 | 每域 Observatory SQLite | 日/周报、热度 |
| 工作状态 | AWR / 项目原仓库 | KCE 不保存副本，仅允许不敏感 opaque work_ref |

## 部署拓扑
个人设备：独立 Vault、知识 Git、能力 Git、BM 项目/进程、KCE local runtime。公司环境独立实例、身份、repo、存储、模型策略。禁止单进程持有两个域凭证；一套代码多实例，不通过 namespace 标签代替隔离。无公司授权时仅在家里试验。允许的公开能力通过审核后独立引入。

## 组件边界
- BM Adapter：仅使用版本固定的公开接口，不改其内部 SQLite。检索字段/读写工具名由 G0 映射。
- Router：采用 BM 搜索或独立轻量元数据索引；没有候选/过期时回退；不复制正文权威源。
- Composer：APM 安装时与运行时选择分离。可走原生发现、代理执行或建议模式；以实测确定。
- Observatory：独立派生库，不上传原始对话。统计与运行时排序解耦，故障时不影响权限。
- Wiki/Governance：生成草稿，不静默覆盖已审知识或发布可执行包。

## 建议工程布局
`packages/kce_core` 公共 ID/策略；`knowledge_router`、`wiki_engine`、`observatory`、`composer`、`adapters`；`jobs/` 批处理；`tests/` 单元/集成/评测。先采用单 Python 包下模块化，不必每模块独立服务。SQLite 单域 WAL、锁、迁移、备份；MCP stdio 优先，REST 可 P2。Windows 为首选验证平台，Linux 为第二平台。安装路径和 Python 版本 G0 固定。
