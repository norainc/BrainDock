# KCE-P06 证据：外部 Skill 双模映射/防删库存档与换机一键离线恢复

- **任务 ID**：`KCE-P06`（基于 `ADR-058`、`KCE-P05`）
- **环境**：Windows，Python `3.13.14`（`runtime/g0/venv`），零新增第三方依赖

## 1. 交付范围
- 新增 [external_skills.py](../../packages/kce_core/external_skills.py) 并在 [cli.py](../../packages/kce_core/cli.py) 开放 `braindock skill register`、`braindock skill list` 与 `braindock restore`：
  - **双模登记（`capabilities/external-skills.json`）**：
    - `reference`：登记上游 `https://` URL、固定 `pinned_ref`、许可证与可选摘要；
    - `archived`：将已审核本地源快照留存到 `capabilities/vendor/<id>/`，锁定逐文件 SHA-256 与整体树摘要，拒绝符号链接、超限与秘密形状；含可执行脚本时自动标 `contains_scripts=True` 与 `script_execution="disabled_by_default"`，绝不自动执行。
  - **换机一键离线恢复（`restore_personal_workspace`）**：重建派生 FTS5、准备 `observatory.sqlite3`、逐文件校验所有 `archived` 外部 Skill 完整性（篡改/缺失立即 fail-closed 抛 `CONFLICT`），验证通过后还原至 `capabilities/active/<id>/` 并输出即贴即用的 MCP 与 Hook 配置片段。

## 2. 定向测试（[test_external_skills_and_restore.py](../../tests/test_external_skills_and_restore.py)）
执行命令：
```powershell
$env:PYTHONPATH='packages'; $env:PYTHONDONTWRITEBYTECODE='1'
.\runtime\g0\venv\Scripts\python.exe -m unittest discover -s tests -p test_external_skills_and_restore.py -v
```
结果：**3/3 通过**（耗时 0.50s），覆盖：非法 URL/缺源/秘密形状/重复登记拒绝、含脚本标记禁止执行、篡改本地存档 `restore` fail-closed `CONFLICT`，以及模拟上游删库 + 换新机删除 `runtime/` 缓存后 100% 离线一键恢复。
