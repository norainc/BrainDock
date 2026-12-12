# KCE-007 · 受控审核、版本 CAS 与即时失效

目标：按 docs/03/09/13/14/15/20 和 ADR-015/020/025/028/029，实现 Knowledge Git 内受控批准记录、候选准备、OS 审核身份、publication revision/CAS、失败关闭与撤回。依赖 KCE-005/006；验收 A04/A11。本轮仍只用合成数据，暂不提交、不部署、不接真实资料。

## 权威与身份

- `.knowledge/review-policy.json` 固定域及允许的 OS principal 指纹；指纹由真实 Windows SID 或 POSIX euid 加域生成，不用环境用户名。引导初始化仅受信内部 API，不提供模型自选 reviewer/role 或通用初始化 CLI。
- `.knowledge/publications.json` 为版本化权威批准元数据，含当前记录及审核变更收据；每次状态变化递增 access_epoch。JSON Schema、严格整数、重复键/域/路径/版本检查；不采用事件 DB 作为权限来源。
- 发布和撤回核验 OS 身份，使用原子 mkdir 的跨进程写锁；读者读取原子替换的 JSON 快照，不需要正式区写权限。崩溃遗留锁由 reviewer 核查，不自动删除或超时接管。BM await 后重新查批准，撤回后的读取不能复用旧授权。已完成输出无法追溯收回；并发测试固定“提交前挂起、撤回提交、旧读恢复”的失败场景。
- 安全依赖整个不可信模型执行空间仅挂 inbox；正式区及 `.knowledge` 仅供受信 read gateway 只读，reviewer 独立身份/通道。只读全 Vault 不可直接交给模型，否则绕过撤权。单宿主同 Administrator 不证明隔离。用固定无网络非 root 容器的三个 UID/挂载实测，Windows 全 Harness 身份部署仍未认证。

## 发布协议

1. reviewer 准备候选：读取 draft 与 checksum，CAS 当前正式 revision/hash；候选位于受控独立 Vault，使用新 asset ID（更新指定现有 ID），不与保留 inbox draft 重复。生成 reviewed、下一 revision、明确来源/related，再经固定 BM 公开 index 规范化。返回候选 SHA，供人查看该精确内容后批准。
2. approve 必须提供候选 ID/SHA；候选变更、draft 变更、旧版本/hash 或 pending 冲突均拒绝。身份来自实际进程，不能从候选正文取权限。
3. 先持久 pending_index/新 epoch，使旧批准失效；旧正式文件用原子 rename 移到受控 history，再验证实际移入的 preimage hash。若竞争导致不同内容，保留双方并失败，不覆盖丢弃。
4. 新正式文件在同目录临时写入/fsync 后用 hard-link 原子 create-only 安装，目标意外出现时冲突，不用覆盖式 os.replace 换正文。临时副本/原版本均保留于失败路径供核查；不自动恢复覆盖。
5. 公开 BM index 及实际 read content/checksum 与候选精确匹配后，二次 CAS 才切 active/新 epoch。中途失败或 BM 改写保持 quarantine/pending，不回滚放行旧版本。并发撤回不得被晚到索引完成覆盖。
6. revoke 立即撤回批准；显式 delete 先 tombstone，再把正文移入受控 history，保留 ID 不复用。外部正文变更/删除在每次 grant lookup 和实际读回前后核对，未审变更不返回。

## 文件与边界

- `publication/identity.py`：OS principal、非敏感域内指纹。
- `publication/io.py`：受控路径、严格 JSON、跨进程锁、原子元数据替换与 create-only 正文安装。
- `publication/authority.py`：bootstrap/prepare/approve/revoke/lookup/status，sources/related 和来源解析状态的审核收据；无任务引擎/全文索引。
- `specs/publication-state.schema.json`：当前状态与收据契约，历史状态不被前台索引当当前授权。
- `adapters/basic_memory_cli.py`：固定已验 BM 1.0.0 的公开 index/read CLI；当前 Python 环境无该版本时不可用，不安装。独立配置/runtime，关闭自更新、遥测和在线模型下载，embed:false。
- CLI 增加受控 review principal/list/prepare/approve/revoke，角色不可选。现有 read/create Adapter 使用 authority.lookup 接缝，不将审批入口暴露为模型工具。
- `tests/test_publication.py`：权限、CAS、候选/draft篡改、pending/故障、来源/epoch、撤回与外部变更、真实跨进程竞争及 CLI 参数负测。
- `docs/evidence/kce007_live.py`：新合成目录，实际 BM 公开接口和固定容器 OS 边界；保留原始失败，不修改 G0 夹具或全局配置。

## 验收顺序与回滚

先 AWR 认领/消费上下文；先写失败测试，再实施；主 agent 负责全部权限与发布逻辑，独立 review-code 只读评审。跑全部 CI、真实 BM 与 OS 负测后同步 docs/03/09/13/15/19/21、证据快照及 AWR。若硬约束未过，KCE-007 保留未完成并禁用接入，不以仅生成代码完成。回滚为停止新入口、保留 pending/history/candidate；恢复由 reviewer 核对，禁止自动重置或覆盖原文。Git 提交继续按用户要求不执行。
