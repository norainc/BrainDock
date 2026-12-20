"""Harness MCP 配置安全校验与合并安装器（KCE-P09）：默认 dry-run、原子写入、保留既有服务与备份。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from ._compat import is_junction
from .deployment import load_deployment
from .errors import KCEError
from .personal_governance import contains_secret_shape

REPO_ROOT = Path(__file__).resolve().parents[2]
SUPPORTED_HARNESSES = frozenset({"codex", "claude", "deepseek", "cursor"})
GOVERNANCE_MODES = frozenset({"strict", "draft_visible"})


def _reject_symlink_ancestors(target: Path) -> Path:
    raw = Path(target)
    for part in (raw, *raw.parents):
        if part.is_symlink() or is_junction(part):
            raise KCEError("FORBIDDEN", "Harness 配置文件路径不允许符号链接")
    return raw.resolve()


def build_harness_snippets(
    config_path: Path,
    *,
    harness: str = "codex",
    governance_mode: str = "draft_visible",
) -> dict:
    """根据已校验的部署配置生成标准 MCP 与只读 Hook 配置片段。"""
    if harness not in SUPPORTED_HARNESSES:
        raise KCEError("INVALID_ARGUMENT", f"不支持的宿主标识: {harness}")
    if governance_mode not in GOVERNANCE_MODES:
        raise KCEError("INVALID_ARGUMENT", f"个人治理模式无效: {governance_mode}")
    cfg = Path(config_path).resolve()
    deployment = load_deployment(cfg)

    py = Path(sys.executable).as_posix()
    mcp_script = REPO_ROOT / "scripts" / "kce-mcp.py"
    hook_script = REPO_ROOT / "scripts" / "braindock-hook.py"
    abs_cfg = cfg.as_posix()

    if mcp_script.is_file():
        mcp_args = ["-I", mcp_script.as_posix(), "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]
    else:
        mcp_args = ["-I", "-m", "kce_core.entrypoints.mcp", "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]

    if hook_script.is_file():
        hook_cmd = f'"{py}" -I "{hook_script.as_posix()}" --config "{abs_cfg}" --harness {harness}'
    else:
        hook_cmd = f'"{py}" -I -m kce_core.entrypoints.hook --config "{abs_cfg}" --harness {harness}'

    return dict(
        domain_id=deployment.domain_id,
        harness=harness,
        governance_mode=governance_mode,
        config=abs_cfg,
        mcp_entry=dict(command=py, args=mcp_args),
        hook_entry=dict(command=hook_cmd),
    )


def check_harness_config(
    config_path: Path,
    target_file: Path,
    *,
    harness: str = "codex",
) -> dict:
    """只读校验宿主 JSON 配置文件中的 BrainDock MCP 接入项。"""
    if harness not in SUPPORTED_HARNESSES:
        raise KCEError("INVALID_ARGUMENT", f"不支持的宿主标识: {harness}")
    cfg = Path(config_path).resolve()
    load_deployment(cfg)
    target = _reject_symlink_ancestors(target_file)

    issues: list[str] = []
    warnings: list[str] = []
    entry_present = False

    if not target.exists():
        issues.append("target_missing: 宿主配置文件不存在")
        return dict(
            valid=False,
            target=target.as_posix(),
            harness=harness,
            entry_present=False,
            issues=issues,
            warnings=warnings,
        )
    if target.is_dir():
        raise KCEError("INVALID_ARGUMENT", "目标路径是目录而非 JSON 配置文件")

    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        issues.append("invalid_json: 配置文件无法解析为合法 UTF-8 JSON")
        return dict(
            valid=False,
            target=target.as_posix(),
            harness=harness,
            entry_present=False,
            issues=issues,
            warnings=warnings,
        )

    if not isinstance(parsed, dict):
        issues.append("invalid_root: 配置文件根节点必须为 JSON 对象")
        return dict(
            valid=False,
            target=target.as_posix(),
            harness=harness,
            entry_present=False,
            issues=issues,
            warnings=warnings,
        )

    servers = parsed.get("mcpServers")
    if not isinstance(servers, dict) or "braindock" not in servers:
        issues.append("missing_braindock: mcpServers 中未配置 braindock 服务")
        return dict(
            valid=False,
            target=target.as_posix(),
            harness=harness,
            entry_present=False,
            issues=issues,
            warnings=warnings,
        )

    entry = servers["braindock"]
    entry_present = True
    if not isinstance(entry, dict):
        issues.append("invalid_entry: mcpServers.braindock 必须为 JSON 对象")
    else:
        cmd = entry.get("command")
        args = entry.get("args")
        if not isinstance(cmd, str) or not cmd.strip():
            issues.append("missing_command: 缺少有效的 Python 可执行路径")
        elif not Path(cmd).exists() and shutil.which(cmd) is None:
            issues.append("command_not_found: command 指向的可执行文件不存在")

        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            issues.append("invalid_args: args 必须为字符串列表")
        else:
            if "-I" not in args:
                issues.append("missing_isolated_flag: 缺少 Python 隔离模式参数 -I")
            if "--derived-fts" not in args:
                warnings.append("derived_fts_not_enabled: 建议启用 --derived-fts 以获得 CJK FTS5 与诚实拒答")
            if "--config" not in args:
                issues.append("missing_config_arg: 缺少 --config 参数")
            else:
                idx = args.index("--config")
                if idx + 1 >= len(args):
                    issues.append("missing_config_value: --config 后缺少路径值")
                else:
                    cfg_val = Path(args[idx + 1]).resolve()
                    if not cfg_val.is_file():
                        issues.append("config_not_found: --config 指向的部署文件不存在")
                    elif cfg_val != cfg:
                        warnings.append("config_mismatch: --config 与当前检查的工作台配置路径不同")
            raw_joined = " ".join(args)
            if contains_secret_shape(raw_joined) is not None:
                issues.append("secret_in_args: MCP 启动参数中检测到疑似秘密形状")

    return dict(
        valid=len(issues) == 0,
        target=target.as_posix(),
        harness=harness,
        entry_present=entry_present,
        issues=issues,
        warnings=warnings,
    )


def install_harness_config(
    config_path: Path,
    target_file: Path,
    *,
    harness: str = "codex",
    governance_mode: str = "draft_visible",
    apply: bool = False,
    backup: bool = True,
) -> dict:
    """安全合并 BrainDock MCP 配置到指定 JSON 文件；默认 dry-run（apply=False），不覆盖既有其他服务。"""
    snippets = build_harness_snippets(config_path, harness=harness, governance_mode=governance_mode)
    target = _reject_symlink_ancestors(target_file)
    if target.exists() and target.is_dir():
        raise KCEError("INVALID_ARGUMENT", "目标路径是目录而非 JSON 配置文件")

    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise KCEError("INVALID_ARGUMENT", "现有目标配置文件不是合法 JSON，拒绝覆盖") from None
        if not isinstance(existing, dict):
            raise KCEError("INVALID_ARGUMENT", "现有目标配置根节点不是 JSON 对象，拒绝覆盖")
    else:
        existing = {}

    merged = dict(existing)
    servers = merged.get("mcpServers")
    if servers is None:
        servers_dict: dict = {}
    elif isinstance(servers, dict):
        servers_dict = dict(servers)
    else:
        raise KCEError("INVALID_ARGUMENT", "现有目标配置中的 mcpServers 不是对象，拒绝覆盖")

    preserved_servers = sorted(k for k in servers_dict if k != "braindock")
    servers_dict["braindock"] = snippets["mcp_entry"]
    merged["mcpServers"] = servers_dict

    backup_path: str | None = None
    if apply:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and backup:
            bak = target.with_name(target.name + ".bak")
            _reject_symlink_ancestors(bak)
            shutil.copyfile(target, bak)
            backup_path = bak.as_posix()

        payload = (json.dumps(merged, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        fd, tmp_name = tempfile.mkstemp(prefix=".braindock-cfg-", suffix=".tmp", dir=str(target.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    return dict(
        applied=bool(apply),
        target=target.as_posix(),
        backup_path=backup_path,
        harness=harness,
        governance_mode=governance_mode,
        mcp_entry=snippets["mcp_entry"],
        hook_entry=snippets["hook_entry"],
        preserved_servers=preserved_servers,
    )
