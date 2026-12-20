# KCE-P09 证据：Harness MCP 配置只读校验与安全合并安装器

- **日期**：2026-12-20
- **任务 ID**：`KCE-P09`（依赖 `KCE-P05` / `KCE-P06`；设计依据 [ADR-059](../19-ADR.md#adr-059--accepted-design2026-12-20交互式审核-tui可选语义向量插件槽位与-harness-配置安全安装)）
- **环境**：Windows / `runtime/g0/venv`（Python 3.13.14），纯标准库实现。

## 交付内容
- [harness_config.py](../../packages/kce_core/harness_config.py)：新增 `build_harness_snippets`、`check_harness_config`（只读校验缺失 `-I`、无效路径、错误 JSON 与参数中疑似秘密形状）与 `install_harness_config`（默认 `apply=False` dry-run、符号链接拒绝、损坏 JSON fail-closed、保留既有其他 `mcpServers` 与字段、写入前生成 `.bak` 备份并原子替换）。
- [cli.py](../../packages/kce_core/cli.py)：开放 `braindock harness check` 与 `braindock harness install [--apply] [--no-backup]`。
- [test_harness_config.py](../../tests/test_harness_config.py)：3 项确定性测试（先测缺 `-I`/坏路径/秘密参数检出、坏 JSON 拒写与 dry-run 零落盘，再测 CLI `install --apply` 保留既有服务 + 备份 + `check` 通过闭环）。

## 验证命令与实际结果
1. 定向测试：
   `PYTHONPATH="packages;tests" runtime\g0\venv\Scripts\python.exe -m unittest tests/test_harness_config.py -v`
   - 结果：**3/3 通过**。
2. 全量离线 CI：
   `runtime\g0\venv\Scripts\python.exe ci/check.py`
   - 结果：退出码 `0`，**383 项测试（382 通过、1 跳过，耗时 110.37s）**，`doctor` 与 `kb validate` 均返回 `ok: true`。

## 结论与回滚
- **结论**：`KCE-P09` 离线确定性验收通过；未触碰本机任何真实用户配置文件。
- **回滚**：从自动生成的 `<target>.bak` 恢复原配置文件即可。
