# KCE-P07 证据：交互式终端批量审核 TUI（`batch-review --interactive`）

- **日期**：2026-12-20
- **任务 ID**：`KCE-P07`（依赖 `KCE-P02` / `KCE-P06`；设计依据 [ADR-059](../19-ADR.md#adr-059--accepted-design2026-12-20交互式审核-tui可选语义向量插件槽位与-harness-配置安全安装)）
- **环境**：Windows / `runtime/g0/venv`（Python 3.13.14），纯标准库实现，无新增第三方依赖。

## 交付内容
- [personal_governance.py](../../packages/kce_core/personal_governance.py)：新增 `format_colored_diff`（ANSI 彩色 diff 与行数上限截断）与 `interactive_review_drafts`（`y/n/s/q` 交互流、UI 渲染至 `stderr`、非 TTY fail-closed、审批前实时 SHA-256 TOCTOU 复核与批量后单次 FTS5 同步）。
- [cli.py](../../packages/kce_core/cli.py)：在 `review batch-review` 新增 `--interactive` / `-i` 与 `--no-color`，并与 `--dry-run`/`--approve`/`--reject` 互斥校验。
- [test_interactive_review.py](../../tests/test_interactive_review.py)：5 项确定性测试（先测秘密拦截、`y` 强制拒绝、审阅期间文件篡改 `CONFLICT`、非法按键与 `EOF`、非 TTY / 互斥参数子进程拒绝，再测彩色 diff + `y/n/s/q` + FTS5 同步闭环）。

## 验证命令与实际结果
1. 定向测试：
   `PYTHONPATH="packages;tests" runtime\g0\venv\Scripts\python.exe -m unittest tests/test_interactive_review.py tests/test_personal_governance.py -v`
   - 结果：**10/10 通过**（4.412s）。
2. 全量离线 CI：
   `runtime\g0\venv\Scripts\python.exe ci/check.py`
   - 结果：退出码 `0`，**383 项测试（382 通过、1 项因本机卷无 8.3 短文件名跳过，耗时 110.37s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## 结论与回滚
- **结论**：`KCE-P07` 离线确定性验收通过；保持 `python -I` 隔离审核边界与 `stdout` JSON 契约。
- **回滚**：不传 `--interactive` 即完全回退至既有 `--dry-run` / `--approve` / `--reject` 批处理路径；无数据迁移。
