# KCE-P08 证据：可选语义向量检索插件槽位（`SemanticVectorIndex`）

- **日期**：2026-12-20
- **任务 ID**：`KCE-P08`（依赖 `KCE-P01` / `KCE-P07`；设计依据 [ADR-059](../19-ADR.md#adr-059--accepted-design2026-12-20交互式审核-tui可选语义向量插件槽位与-harness-配置安全安装)）
- **环境**：Windows / `runtime/g0/venv`（Python 3.13.14），纯标准库实现（SQLite WAL + float32 BLOB），核心零新增第三方依赖。

## 交付内容
- [semantic_slot.py](../../packages/kce_core/semantic_slot.py)：新增 `EmbeddingProvider` 协议、纯标准库确定性本地 `LocalCharNgramEmbeddingProvider`、`SemanticVectorIndex`（`application_id=0x4B434556`、仅索引已批准正式知识快照、默认拒绝 `is_cloud=True`、增量同步、余弦相似度检索）与只读检查 `inspect_semantic_readonly`。
- [router.py](../../packages/kce_core/router.py)：`KnowledgeRouter` 新增默认关闭的可选 `semantic_index=None`；硬拒答（`alien_chars`、`absent_latin > 0`、`reference_only`、`empty_index`）绝不被绕过；支持同义召回与 FTS5 混合评分；任何提供商崩溃、维度异常、NaN/Inf 或坏库均安全降级回 FTS5（`degraded: ["semantic_unavailable"]`）。
- [workspace_status.py](../../packages/kce_core/workspace_status.py)：`workspace_status` 新增只读 `semantic` 状态字段。
- [test_semantic_slot.py](../../tests/test_semantic_slot.py)：4 项确定性测试（先测云端默认 `FORBIDDEN`、跨域 `FORBIDDEN`、崩溃/NaN/错维/零向量/坏库降级、硬拒答不绕过与不索引草稿/剪藏，再测纯 FTS5 漏召回时的同义词救援、增量同步与撤权即时失效）。

## 验证命令与实际结果
1. 定向测试：
   `PYTHONPATH="packages;tests" runtime\g0\venv\Scripts\python.exe -m unittest tests/test_semantic_slot.py tests/test_derived_fts.py -v`
   - 结果：**12/12 通过**（7.800s）。
2. 全量离线 CI：
   `runtime\g0\venv\Scripts\python.exe ci/check.py`
   - 结果：退出码 `0`，**383 项测试（382 通过、1 跳过，耗时 110.37s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## 结论与回滚
- **结论**：`KCE-P08` 离线确定性验收通过；默认关闭，零侵入既有检索路径。
- **回滚**：保持 `semantic_index=None` 并删除派生 `runtime/semantic_vectors.sqlite3` 即可完全回退。
