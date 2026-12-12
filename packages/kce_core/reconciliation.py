"""外部同步后的只读检查与索引协调；不联网、不解决或覆盖 Git 冲突。"""
import hashlib
import os
from pathlib import Path
import subprocess

from .errors import KCEError
from .knowledge import note_paths, read_note_bytes
from .validation import validate_knowledge_files


def require_clean_git(root: Path) -> str:
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    def call(*arguments):
        try:
            result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
                                     "-C", str(root), *arguments], env=environment, capture_output=True, timeout=10)
            if result.returncode:
                raise KCEError("UNAVAILABLE", "Git 工作区不可检查")
            return result.stdout
        except (OSError, subprocess.TimeoutExpired):
            raise KCEError("UNAVAILABLE", "Git 检查不可用") from None
    if call("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise KCEError("CONFLICT", "Git 存在本地变更或冲突；停止同步协调")
    revision = call("rev-parse", "--verify", "HEAD").decode("ascii").strip()
    return revision


async def reconcile(root: Path, index, *, require_git: bool = False) -> dict:
    """index 是受信公开 CLI 调用；不接收模型提供的命令或环境。"""
    root = Path(root).resolve()
    revision = require_clean_git(root) if require_git else None
    paths = list(note_paths(root))
    validate_knowledge_files(paths)
    before = {path.relative_to(root).as_posix(): hashlib.sha256(read_note_bytes(path, 1024 * 1024)).hexdigest() for path in paths}
    try:
        await index()
    except KCEError:
        raise
    except Exception:
        raise KCEError("UNAVAILABLE", "公开索引调用失败；保留文件供核查") from None
    after = {path.relative_to(root).as_posix(): hashlib.sha256(read_note_bytes(path, 1024 * 1024)).hexdigest() for path in note_paths(root)}
    if before != after:
        raise KCEError("CONFLICT", "索引改变知识文件；保留差异，必须复审")
    if require_git and require_clean_git(root) != revision:
        raise KCEError("CONFLICT", "索引期间 Git 版本变化")
    return {"state": "indexed", "note_count": len(before), "git_revision": revision}
