# KCE-P04 证据：BrainDock 产品理念留存、原子网关接线与只读 Hook 启动器

- **任务 ID**：`KCE-P04`（基于 `ADR-058`、`KCE-P01`–`KCE-P03`）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），零新增第三方依赖

## 1. 交付范围
- **产品理念与架构宣言**：新增 [PRODUCT-PHILOSOPHY-BRAINDOCK.md](../PRODUCT-PHILOSOPHY-BRAINDOCK.md)，留存“强原子底座 + 模型自由组合 + 薄 Skill 检查单”、Skill 三层边界与四问过滤器、L1/L2 分层治理与 `strict/draft_visible` 两档模式，以及 2026 竞品差异化定位。
- **3 个极简声明式种子 Skill**：新增 [braindock-recall.md](../../examples/skills/braindock-recall.md)、[braindock-capture.md](../../examples/skills/braindock-capture.md)、[braindock-distill.md](../../examples/skills/braindock-distill.md)，不重复造 Harness 内置通用能力。
- **最后 100 米原子接线**：
  - [harness.py](../../packages/kce_core/harness.py)：`TOOL_SCHEMAS` 新增受白名单控制的 `kb_clue` 原子工具（仅追加 L1 线索、拦截秘密与注入）；`load_gateway` 新增可选 `use_derived_fts` 与 `governance_mode` 参数（默认保持 100% 向后兼容）。
  - [harness_mcp.py](../../packages/kce_core/adapters/harness_mcp.py)：为 `kb_clue` 配置准确的 `readOnlyHint=False` 与非发布说明。
  - [kce-mcp.py](../../scripts/kce-mcp.py)：新增 `--derived-fts` 与 `--governance-mode {strict,draft_visible}` 启动参数。
  - 新增 [braindock-hook.py](../../scripts/braindock-hook.py)：独立 `python -I` 只读 Prompt Hook 启动器（UTF-8 stdin/stdout、零写权、逐条核验 `PublicationAuthority`、异常静默返回 `{}` 不崩溃宿主）。

## 2. 定向测试（[test_braindock_wiring.py](../../tests/test_braindock_wiring.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_braindock_wiring.py -v
```
结果：**2/2 通过**（耗时 1.83s），覆盖 `kb_clue` 白名单/秘密/注入拒绝 + `draft_visible` 即时召回，以及 `python -I scripts/braindock-hook.py` 真实子进程隔离、无关问句零注入与高置信 `additionalContext` 注入。
