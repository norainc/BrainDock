"""P1 周治理共享基础设施：单域目录校验、Git 隔离、ISO 周解析与 SQLite 域绑定。"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from uuid import uuid4

from .deployment import resolve_within
from .errors import KCEError
from ._compat import is_junction

WEEK_PATTERN = re.compile(r"^([0-9]{4})-W(0[1-9]|[1-4][0-9]|5[0-3])$")
COMMIT_SHA_PATTERN = re.compile(r"^[0-9a-f]{40,64}$")


def checked_subpath(root: Path, relative: str, error_message: str = "路径不允许链接") -> Path:
    """校验相对路径属于 root，且路径组件不含符号链接或 junction。"""
    path = resolve_within(root, relative)
    lexical = root / relative.replace("\\", "/")
    for component in (lexical, *lexical.parents):
        if component.is_symlink() or is_junction(component):
            raise KCEError("FORBIDDEN", error_message)
        if component == root:
            break
    return path


def checked_dir(root: Path, label: str) -> Path:
    path = Path(root).absolute()
    for component in (path, *path.parents):
        if component.is_symlink() or is_junction(component):
            raise KCEError("FORBIDDEN", f"{label}根目录不允许链接")
    if not path.is_dir():
        raise KCEError("UNAVAILABLE", f"{label}根目录不可用")
    return path.resolve()


def validate_independent_roots(named_roots: list[tuple[str, Path]], *, message: str = "根目录必须独立且不重叠") -> list[Path]:
    resolved = [checked_dir(path, label) for label, path in named_roots]
    for i, first in enumerate(resolved):
        for second in resolved[i + 1:]:
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise KCEError("FORBIDDEN", message)
    return resolved


def parse_as_of_and_week(as_of: datetime | None, schedule_bucket: str | None) -> tuple[datetime, str]:
    if as_of is None:
        current = datetime.now(timezone.utc)
    else:
        if not isinstance(as_of, datetime) or as_of.tzinfo is None:
            raise KCEError("INVALID_ARGUMENT", "任务基准时间必须包含时区")
        current = as_of.astimezone(timezone.utc)
    if schedule_bucket is None:
        iso_year, iso_week, _ = current.date().isocalendar()
        return current, f"{iso_year:04d}-W{iso_week:02d}"
    if not isinstance(schedule_bucket, str):
        raise KCEError("INVALID_ARGUMENT", "周报周期格式无效")
    match = WEEK_PATTERN.fullmatch(schedule_bucket)
    if match is None:
        raise KCEError("INVALID_ARGUMENT", "周报周期必须为 YYYY-Www")
    try:
        date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
    except ValueError:
        raise KCEError("INVALID_ARGUMENT", "周报 ISO 周序号无效") from None
    return current, schedule_bucket


def parse_cli_as_of(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        if len(value) == 10:
            parsed_date = date.fromisoformat(value)
            return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed
    except ValueError:
        raise KCEError("INVALID_ARGUMENT", "任务基准时间无效") from None


def week_utc_bounds(schedule_bucket: str) -> tuple[str, str]:
    match = WEEK_PATTERN.fullmatch(schedule_bucket)
    if match is None:
        raise KCEError("INVALID_ARGUMENT", "周报周期必须为 YYYY-Www")
    monday = date.fromisocalendar(int(match.group(1)), int(match.group(2)), 1)
    next_monday = monday + timedelta(days=7)
    return monday.isoformat() + "T00:00:00Z", next_monday.isoformat() + "T00:00:00Z"


def git_env(root: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CEILING_DIRECTORIES=str(root.parent),
    )
    return env


def run_git(root: Path, *arguments: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull, "-C", str(root), *arguments],
            env=git_env(root),
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise KCEError("UNAVAILABLE", "Git 检查不可用") from None
    if result.returncode != 0:
        raise KCEError("UNAVAILABLE", "Git 工作区不可检查")
    return result.stdout


def inspect_git_root(root: Path, *, require_git: bool) -> str | None:
    dot_git = root / ".git"
    if dot_git.is_symlink() or is_junction(dot_git):
        raise KCEError("FORBIDDEN", "Git 元数据不允许链接")
    if not dot_git.exists():
        if require_git:
            raise KCEError("UNAVAILABLE", "缺少受控 Git 仓库")
        return None
    toplevel = Path(run_git(root, "rev-parse", "--show-toplevel").decode("utf-8", errors="replace").strip()).resolve()
    if toplevel != root.resolve():
        raise KCEError("FORBIDDEN", "Git 仓库根与受控域根目录不一致")
    if run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all"):
        raise KCEError("CONFLICT", "Git 存在未提交变更或冲突；停止治理分析")
    head = run_git(root, "rev-parse", "--verify", "HEAD").decode("ascii", errors="replace").strip()
    if not COMMIT_SHA_PATTERN.fullmatch(head):
        raise KCEError("UNAVAILABLE", "Git HEAD 版本格式无效")
    return head


def git_diff_entries(root: Path, prev_head: str | None, curr_head: str | None) -> list[dict]:
    if not prev_head or not curr_head or prev_head == curr_head:
        return []
    if not COMMIT_SHA_PATTERN.fullmatch(prev_head) or not COMMIT_SHA_PATTERN.fullmatch(curr_head):
        return []
    raw = run_git(root, "diff", "--name-status", "-z", prev_head, curr_head)
    tokens = [token.decode("utf-8", errors="replace") for token in raw.split(b"\x00") if token]
    entries, index = [], 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if index >= len(tokens):
            break
        path = tokens[index].replace("\\", "/")
        index += 1
        if status.startswith(("R", "C")) and index < len(tokens):
            new_path = tokens[index].replace("\\", "/")
            index += 1
            entries.append(dict(status=status, path=new_path, old_path=path))
        else:
            entries.append(dict(status=status, path=path))
    return sorted(entries, key=lambda item: (item["path"], item["status"]))


def write_temp_file(target_path: Path, data_bytes: bytes) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target_path.with_name("." + target_path.name + "." + uuid4().hex + ".tmp")
    with open(temp_path, "wb") as handle:
        handle.write(data_bytes)
        handle.flush()
        os.fsync(handle.fileno())
    return temp_path


class DomainSQLiteStore:
    """单域 SQLite WAL 存储基类；强制域绑定与版本校验。"""

    DB_NAME: str = ""
    APP_ID: int = 0
    MIGRATION: Path = Path()
    LABEL: str = "存储"

    def __init__(self, runtime_root: Path, domain_id: str, *, create: bool = False, timeout: float = 0.2):
        self.root = Path(runtime_root).absolute()
        if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
            raise KCEError("INVALID_ARGUMENT", f"{self.LABEL}域标识无效")
        for component in (self.root, *self.root.parents):
            if component.is_symlink() or is_junction(component):
                raise KCEError("FORBIDDEN", f"{self.LABEL} runtime 不允许链接")
        if not self.root.is_dir():
            raise KCEError("UNAVAILABLE", f"{self.LABEL} runtime 尚未准备")
        self.domain_id = domain_id
        self.timeout = timeout
        self.path = checked_subpath(self.root, self.DB_NAME, f"{self.LABEL}路径不允许链接")
        if not self.path.exists():
            if not create:
                raise KCEError("UNAVAILABLE", f"{self.LABEL}库尚未初始化")
            self._initialize()
        with self._connect(readonly=True):
            pass

    def _paths(self):
        for suffix in ("", "-wal", "-shm", "-journal"):
            checked_subpath(self.root, self.DB_NAME + suffix, f"{self.LABEL}路径不允许链接")

    def _initialize(self):
        self._paths()
        try:
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            connection = sqlite3.connect(self.path, timeout=self.timeout)
            try:
                if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise KCEError("UNAVAILABLE", "SQLite WAL 不可用")
                connection.execute("BEGIN IMMEDIATE")
                for statement in self.MIGRATION.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute("INSERT INTO deployment VALUES (1, ?)", (self.domain_id,))
                connection.execute(f"PRAGMA application_id={self.APP_ID}")
                connection.execute("PRAGMA user_version=1")
                connection.commit()
            finally:
                connection.close()
        except KCEError:
            raise
        except (OSError, sqlite3.Error):
            raise KCEError("UNAVAILABLE", f"{self.LABEL}库初始化失败；保留文件供核查") from None

    @contextmanager
    def _connect(self, *, readonly: bool = False):
        self._paths()
        connection = None
        try:
            connection = sqlite3.connect(
                self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
                uri=True,
                timeout=self.timeout,
            )
            if connection.execute("PRAGMA application_id").fetchone()[0] != self.APP_ID:
                raise KCEError("UNSUPPORTED", f"{self.LABEL}库不属于已识别的 KCE 格式")
            if connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                raise KCEError("UNSUPPORTED", f"{self.LABEL}库未使用已验证的 WAL 模式")
            if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise KCEError("UNSUPPORTED", f"{self.LABEL}库版本未验证，禁止自动迁移")
            if connection.execute("SELECT version FROM schema_version").fetchall() != [(1,)]:
                raise KCEError("UNSUPPORTED", f"{self.LABEL}库版本记录不一致")
            if connection.execute("SELECT domain_id FROM deployment WHERE singleton=1").fetchone() != (self.domain_id,):
                raise KCEError("FORBIDDEN", f"{self.LABEL}库不属于当前域")
            yield connection
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", f"{self.LABEL}库暂不可用") from None
        finally:
            if connection is not None:
                connection.close()
