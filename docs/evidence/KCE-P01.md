# KCE-P01 证据：独立派生 SQLite FTS5 检索引擎与诚实拒答

- **任务 ID**：`KCE-P01`（依赖 `KCE-P00` / `ADR-058`、`KCE-007`、`KCE-008`、`KCE-009`）
- **目标验收门**：`P-G1`（派生 FTS5 检索子项）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），内置 SQLite `3.50.4`（原生 `fts5` + `fts5vocab`，零新增第三方依赖）

## 1. 实现范围
- 新增 [derived_fts.py](../../packages/kce_core/derived_fts.py)：单域可重建 SQLite WAL 派生索引（`application_id=0x4B434546`、`user_version=1`），仅同步 `PublicationAuthority` 当前有效已批准快照，不触碰 `inbox/` 草稿或 Basic Memory 内部 DB。
  - 中英双语预切分：NFKC 归一化 + CJK bigram + 拉丁词项 + `fts5vocab` 双字 `wordness >= 0.12` 消噪。
  - 字段加权 BM25（`title=4.0`、`tags=3.0`、`body=1.0`）与外部参考剪藏（`type: source` / `sources/`）分离标记。
  - 本地确定性诚实拒答信号：整库未现非虚词汉字（`alien_chars`）与库外拉丁实词（`outside_words`）。
  - 安全与失效边界：绑定 `domain_id`、`access_epoch` 与 `commit_stamp_sha256`；坏库/缺库 fail-closed（`UNAVAILABLE`）；非自动同步模式下控制面变化立即拒绝（`STALE_INDEX`）。
- 扩展 [router.py](../../packages/kce_core/router.py)：`KnowledgeRouter` 支持可选 `derived_fts` 参数，默认 `None` 保持 100% 向后兼容；启用时仍完整经过 `safe_note_path`、批准核验、正文读回、`review_after` 检查、`WikiService` 预算投影与末尾 `revalidate`。

## 2. 定向单元测试（[test_derived_fts.py](../../tests/test_derived_fts.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_derived_fts.py -v
```
结果：**8/8 通过**（耗时 4.95s），覆盖：
1. 未审草稿永不被索引或返回；
2. 撤权即时失效（`auto_sync=False` 抛 `STALE_INDEX`，`auto_sync=True` 同步剔除）；
3. 跨域 `FORBIDDEN`、缺库/坏库 fail-closed `UNAVAILABLE`；
4. 过期 `review_after` 返回 `evidence_required` 与预算超限 `budget_exceeded`；
5. 中文生字 `alien_chars` 与库外拉丁词 `outside_words` 诚实拒答；
6. 外部参考剪藏 `reference_only` 标记与低于自有规则页排序；
7. CJK bigram 抗零散单字干扰与自然语言中文长问句命中；
8. 删除派生 SQLite 文件后自动无损重建。

## 3. 1,000 篇合成笔记 A/B 对照基准（[kce_p01_bench.py](kce_p01_bench.py)）
执行命令：
```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe docs\evidence\kce_p01_bench.py
```
实测结果（1,000 篇合成已审笔记，20 道中文自然语言可答问句 + 10 道库外对抗问句）：

| 指标 | 旧基线（Top 30 窗口 + 单字覆盖） | 新派生 SQLite FTS5 | 变化 |
|---|---:|---:|---|
| 1k 笔记首次建索引耗时 | — | `1,947.62 ms` | < 2s |
| Top-1 准确率（20 题） | `17 / 20` (85%) | **`20 / 20` (100%)** | **+15 pp** |
| Recall@5（20 题） | `17 / 20` (85%) | **`20 / 20` (100%)** | **+15 pp** |
| 对抗问句诚实拒答（10 题） | `10 / 10` (100%) | **`10 / 10` (100%)** | 0 误引 |
| 查询中位延迟 p50 | `244.24 ms` | **`30.80 ms`** | **提速 7.9×** |
| 查询 p95 延迟 | `263.24 ms` | `274.49 ms` | 达标（≤ 500 ms） |

## 4. 限制与回滚
- 本轮基准为离线合成笔记，尚未在真实个人库与真实大模型端到端问答中验证（留 `KCE-P03` / `P-G2`）。
- 回滚方式：不传 `derived_fts` 参数（默认仍走既有 BM 路径），或回退 `packages/kce_core/derived_fts.py`、`packages/kce_core/router.py` 与 `tests/test_derived_fts.py`。
