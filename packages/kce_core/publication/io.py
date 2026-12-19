"""受控文件 IO；原子元数据快照、单写锁及不覆盖正文安装。"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from uuid import uuid4

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from ..deployment import resolve_within
from ..errors import KCEError
from .._compat import is_junction

LIMIT = 8 * 1024 * 1024


def checked(root: Path, relative: str) -> Path:
    path = resolve_within(root, relative)
    lexical = root / relative.replace("\\", "/")
    for component in (lexical, *lexical.parents):
        if component.is_symlink() or is_junction(component):
            raise KCEError("FORBIDDEN", "审核路径不允许链接")
        if component == root:
            break
    return path


def strict_json(path: Path) -> dict:
    return strict_json_snapshot(path)[0]


def strict_json_snapshot(path: Path):
    """返回同一次有界读取的严格对象和原始字节摘要。"""
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError()
            value[key] = item
        return value
    try:
        with path.open("rb") as file:
            raw = file.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError()
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        if not isinstance(result, dict):
            raise ValueError()
        return result, hashlib.sha256(raw).hexdigest()
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise KCEError("UNAVAILABLE", "审核元数据不可用，禁止自动修复") from None


def publication_state_snapshot(path: Path):
    """新读原始字节并校验；不跨调用保留可变批准状态或权限。"""
    from ..validation import validated_publication_json
    return validated_publication_json(publication_state_bytes(path))


def publication_state_bytes(path: Path):
    """每次有界新读；调用者必须独立核对路径与输入摘要。"""
    try:
        with path.open("rb") as file:
            raw = file.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError()
    except (OSError, ValueError):
        raise KCEError("UNAVAILABLE", "批准元数据不可用，禁止自动修复") from None
    return raw


def write_new(path: Path, raw: bytes, *, mode=0o644):
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
        with os.fdopen(descriptor, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
    except FileExistsError:
        raise KCEError("CONFLICT", "目标已存在，保留原文件") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "文件写入未确认完成，保留现场") from None


def atomic_json(path: Path, value: dict, *, initial=False):
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(raw) > LIMIT:
        raise KCEError("BUDGET_EXCEEDED", "审核元数据超过预算")
    if initial:
        write_new(path, raw)
        return
    temporary = path.with_name("." + path.name + "." + uuid4().hex + ".tmp")
    write_new(temporary, raw)
    try:
        os.replace(temporary, path)
    except OSError:
        raise KCEError("UNAVAILABLE", "审核快照替换失败，保留现场") from None


def private_directory(root: Path, relative: str) -> Path:
    directory = checked(root, relative)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        ignore = checked(root, relative + "/.gitignore")
        if ignore.exists():
            if ignore.read_bytes() != b"*\n":
                raise KCEError("CONFLICT", "私有审核目录的 Git 忽略策略不一致")
        else:
            write_new(ignore, b"*\n")
        return directory
    except OSError:
        raise KCEError("UNAVAILABLE", "私有审核目录不可用，保留现场") from None


@contextmanager
def writer_lock(root: Path):
    path = checked(root, ".knowledge/writer.lock")
    try:
        path.mkdir()
    except FileExistsError:
        raise KCEError("CONFLICT", "审核写锁占用或需人工恢复，不自动接管") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "审核写锁不可用") from None
    try:
        yield
    finally:
        try:
            path.rmdir()
        except OSError:
            raise KCEError("UNAVAILABLE", "审核锁未释放，核查状态后人工处理") from None


def install_new(path: Path, raw: bytes):
    temporary = path.with_name("." + path.name + "." + uuid4().hex + ".tmp")
    write_new(temporary, raw)
    try:
        os.link(temporary, path)  # create-only，目标竞争出现时不覆盖。
        temporary.unlink()
    except FileExistsError:
        raise KCEError("CONFLICT", "正文目标竞争出现，保留双方") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "正文安装失败，保留候选与旧版本") from None


def commit_lock_path(root: Path) -> Path:
    return checked(root, ".knowledge/commit.lock")


@contextmanager
def commit_lock(root: Path, *, required: bool = False, timeout_seconds: float = 2.0):
    """只读句柄跨进程协调锁；协调提交临界区与写入口状态切换。"""
    path = commit_lock_path(root)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if required:
            raise KCEError("UNAVAILABLE", "跨进程协调锁未预置") from None
        yield
        return
    except OSError:
        raise KCEError("UNAVAILABLE", "跨进程协调锁不可访问") from None
    if not stat.S_ISREG(info.st_mode):
        raise KCEError("FORBIDDEN", "跨进程协调锁文件类型无效")
    try:
        stream = path.open("rb")
    except OSError:
        raise KCEError("UNAVAILABLE", "跨进程协调锁不可用") from None
    acquired = False
    try:
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except (PermissionError, BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    raise KCEError("UNAVAILABLE", "跨进程协调锁繁忙") from None
                time.sleep(0.005)
        yield
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        stream.close()
