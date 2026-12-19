"""BrainDock 个人工作台一键初始化（KCE-P05）：严格隔离源码仓与个人资产。"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sys

from .derived_fts import DerivedFTSIndex
from .errors import KCEError
from .harness import TOOL_SCHEMAS
from .observatory.store import EventStore
from .publication.authority import PublicationAuthority
from ._compat import is_junction, resource_path

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_SKILLS_DIR = resource_path("examples/skills")


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def init_personal_workspace(
    target_dir: Path,
    *,
    domain_id: str = "personal",
    harness: str = "codex",
    harness_version: str = "0.174",
    governance_mode: str = "draft_visible",
    allow_inside_repo: bool = False,
) -> dict:
    """在独立目录初始化个人 BrainDock 工作台（不覆盖既有数据，不污染源码仓）。"""
    if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", domain_id):
        raise KCEError("INVALID_ARGUMENT", "域标识格式无效")
    if harness not in ("codex", "claude", "deepseek", "cursor"):
        raise KCEError("INVALID_ARGUMENT", "不支持的宿主标识")
    if governance_mode not in ("strict", "draft_visible"):
        raise KCEError("INVALID_ARGUMENT", "个人治理模式必须为 strict 或 draft_visible")

    raw_target = Path(target_dir)
    if raw_target.is_symlink() or is_junction(raw_target):
        raise KCEError("FORBIDDEN", "工作台路径不允许符号链接")
    base = raw_target.resolve()
    if not allow_inside_repo and _is_within(base, REPO_ROOT):
        raise KCEError("FORBIDDEN", "个人工作台不得创建在 BrainDock 源码仓库内部，请使用独立目录")

    config_path = base / "personal.yaml"
    policy_path = base / "personal.harness.json"
    if config_path.exists() or policy_path.exists() or (base / "knowledge" / ".knowledge").exists():
        raise KCEError("CONFLICT", "目标目录已初始化 BrainDock 工作台，拒绝覆盖")

    knowledge_root = base / "knowledge"
    capability_root = base / "capabilities"
    runtime_root = base / "runtime"
    for folder in (
        knowledge_root / "inbox" / "notes",
        knowledge_root / "wiki",
        knowledge_root / "principles",
        knowledge_root / "experience",
        knowledge_root / "sources",
        capability_root / "drafts",
        capability_root / "seed-skills",
        runtime_root,
    ):
        folder.mkdir(parents=True, exist_ok=True)

    # 复制 3 个声明式种子 Skill 作为只读参考模板
    copied_seeds: list[str] = []
    if SEED_SKILLS_DIR.is_dir():
        for seed in sorted(SEED_SKILLS_DIR.glob("braindock-*.md")):
            dest = capability_root / "seed-skills" / seed.name
            shutil.copyfile(seed, dest)
            copied_seeds.append(f"capabilities/seed-skills/{seed.name}")

    # 写入部署配置（通过 doctor 校验）
    config_text = (
        f"domain_id: {domain_id}\n"
        "knowledge_root: ./knowledge\n"
        "capability_root: ./capabilities\n"
        "runtime_root: ./runtime\n"
        "review:\n"
        "  agent_write_mode: draft_only\n"
        "  publish_requires_human: true\n"
        "network:\n"
        "  default_deny: true\n"
        "observatory:\n"
        "  retain_events_days: 30\n"
        "  retain_daily_days: 180\n"
        "  heat_half_life_days: 14\n"
        "composer:\n"
        "  mode: recommendation_only\n"
        "  max_skills: 3\n"
        "  max_tools: 3\n"
        "  max_context_tokens: 4000\n"
        "  max_tool_calls: 8\n"
    )
    config_path.write_text(config_text, encoding="utf-8", newline="\n")

    # 写入受控 Harness 白名单策略（启用全部 7 个原子工具）
    policy = dict(
        version=1,
        domain_id=domain_id,
        harness=harness,
        harness_version=harness_version,
        model_provider=None,
        allowed_tools=list(TOOL_SCHEMAS),
        access_epoch=1,
        capture_scope="personal",
    )
    policy_path.write_text(json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    # 写入个人私有仓 .gitignore：排除可重建的派生索引与本地机器态文件，仅同步知识与能力权威源
    gitignore_path = base / ".gitignore"
    if not gitignore_path.exists():
        gitignore_text = (
            "# BrainDock derived & machine-local state (rebuilt offline by `braindock restore`)\n"
            "runtime/\n"
            "*.sqlite3\n"
            "*.sqlite3-wal\n"
            "*.sqlite3-shm\n"
            ".obsidian/workspace*.json\n"
            ".DS_Store\n"
            "Thumbs.db\n"
        )
        gitignore_path.write_text(gitignore_text, encoding="utf-8", newline="\n")

    # 写入 .gitattributes：跨平台统一 LF，防止 Windows 换机 clone 破坏外部 Skill 存档 SHA-256
    gitattributes_path = base / ".gitattributes"
    if not gitattributes_path.exists():
        gitattributes_path.write_text("* text=auto eol=lf\n", encoding="utf-8", newline="\n")

    # 初始化批准权威、派生 FTS5 索引与脱敏事件库
    authority = PublicationAuthority.bootstrap(knowledge_root, domain_id)
    fts = DerivedFTSIndex(runtime_root / "derived_fts.sqlite3", domain_id, auto_sync=True)
    fts.sync(authority)
    EventStore(runtime_root, domain_id, create=True)

    py = Path(sys.executable).as_posix()
    mcp_script_path = REPO_ROOT / "scripts" / "kce-mcp.py"
    hook_script_path = REPO_ROOT / "scripts" / "braindock-hook.py"
    abs_cfg = config_path.as_posix()

    if mcp_script_path.is_file():
        mcp_args = ["-I", mcp_script_path.as_posix(), "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]
    else:
        mcp_args = ["-I", "-m", "kce_core.entrypoints.mcp", "--config", abs_cfg, "--derived-fts", "--governance-mode", governance_mode]
    if hook_script_path.is_file():
        hook_cmd = f'"{py}" -I "{hook_script_path.as_posix()}" --config "{abs_cfg}" --harness {harness}'
    else:
        hook_cmd = f'"{py}" -I -m kce_core.entrypoints.hook --config "{abs_cfg}" --harness {harness}'

    return dict(
        workspace=base.as_posix(),
        domain_id=domain_id,
        config=abs_cfg,
        policy=policy_path.as_posix(),
        governance_mode=governance_mode,
        seed_skills=copied_seeds,
        mcp_snippet={
            "mcpServers": {
                "braindock": {
                    "command": py,
                    "args": mcp_args,
                }
            }
        },
        hook_snippet={
            "command": hook_cmd
        },
    )
