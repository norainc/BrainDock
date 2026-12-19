# KCE-P02 证据：个人分层写入治理（L1 线索轻量写 + L2 极简批量审核）

- **任务 ID**：`KCE-P02`（依赖 `KCE-P00` / `ADR-058`、`KCE-P01`、`KCE-007`）
- **目标验收门**：`P-G1`（个人分层治理与审核减摩子项）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），零新增第三方依赖

## 1. 实现范围
- 新增 [personal_governance.py](../../packages/kce_core/personal_governance.py)：
  - **L1 轻量线索写入（`append_personal_clue`）**：严格限定写入 `inbox/notes/YYYY-MM-DD.md`，强制单行、长度 ≤ 500 字符、禁止换行/`---` frontmatter 注入、拦截 7 类已知秘密形状（私钥、AWS Key、GitHub Token、`sk-` Key、Google API Key、Bearer Token、`password/api_key` 键值对），不入正式批准表也不入派生 FTS5 索引。
  - **L2 待审草稿扫描（`scan_pending_drafts`）**：扫描 `inbox/*.md`（自动排除 `inbox/notes/` 与 `inbox/rejected/`），校验 Schema/来源/秘密形状并生成与目标页的 unified diff、sha256 及 CAS 版本期望。
  - **L2 极简批量审核（`review_draft_batch`）**：按 `approve` / `reject` / `skip` 批量处理；批准完整走 `PublicationAuthority.prepare` + `approve` CAS 路径并同步刷新 `DerivedFTSIndex`；拒绝将草稿移至 `inbox/rejected/`，不触碰正式区。
  - **两档检索可见性开关（`governance_mode="strict" | "draft_visible"`）**：默认 `strict` 仅查已审正式页；开启 `draft_visible` 时通过 `search_unreviewed_drafts` 额外返回独立 `draft_hints`（显式标 `trust="unreviewed_draft"`，绝不混入正式 `hits`，自动过滤秘密形状与 `inbox/rejected/`）。
- 扩展 [cli.py](../../packages/kce_core/cli.py)：在受控 `python -I scripts/kce-reviewer.py` 下新增 `batch-review` 子命令（支持 `--dry-run` 预览 diff 与 `--approve` / `--reject` 批量执行）。

## 2. 定向单元测试（[test_personal_governance.py](../../tests/test_personal_governance.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_personal_governance.py -v
```
结果：**4/4 通过**（耗时 1.48s），覆盖：
1. L1 线索对 6 类秘密形状（`FORBIDDEN`）、超长/换行/frontmatter 注入（`INVALID_ARGUMENT`）的拦截；
2. L1 线索永不进入 L2 待审列表、永不被派生 FTS5 索引或污染正式检索；
3. 批量审核拒绝非 `inbox/` 越权路径、L1 线索路径与含秘密草稿（`FORBIDDEN`）；
4. 完整个人闭环：L1 线索写入 → L2 草稿扫描（含 diff）→ 批量批准/拒绝/跳过 → 派生 FTS5 自动同步命中 → 撤权即时失效。

## 3. 限制与回滚
- 有限秘密形状扫描仅覆盖 7 类已知模式，不等价于企业 DLP；`batch-review` 仍要求通过 `python -I scripts/kce-reviewer.py` 运行。
- 回滚方式：移除 `packages/kce_core/personal_governance.py`、`tests/test_personal_governance.py` 及 `cli.py` 中 `batch-review` 分支，不影响既有单条审核流程。
