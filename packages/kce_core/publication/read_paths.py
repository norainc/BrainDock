"""Windows完整只读边界内的有界名称快照；不保留授权或跨边界路径结论。"""
import os
from pathlib import Path
import stat

from ..deployment import normalized_relative_path
from ..errors import KCEError


class _Fallback(Exception):
    pass


def _metadata(path, *, missing=False):
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        if missing:
            return None
        raise KCEError("UNAVAILABLE", "完整路径边界不可用") from None
    except (OSError, ValueError):
        raise KCEError("UNAVAILABLE", "无法核对路径元数据") from None
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or getattr(info, "st_reparse_tag", 0)):
        raise KCEError("FORBIDDEN", "知识路径不允许重解析点")
    return info


def _identity(info):
    return info.st_dev, info.st_ino, info.st_mode, getattr(info, "st_file_attributes", None)


class _WindowsReadPathPass:
    max_directories = 128
    max_entries = 4096
    max_parents = 256

    def __init__(self, root, owner, context):
        self.root, self.owner, self.context = root, owner, context
        self.active = True
        self.parents, self.directories = {}, {}
        self.entries = 0
        for path in (root, *root.parents):
            self._parent(path)

    def _parent(self, path):
        key = str(path)  # WindowsPath会合并大小写；真实不同目录必须保持独立。
        if key not in self.parents:
            if len(self.parents) >= self.max_parents:
                raise _Fallback()
            info = _metadata(path)
            if (not stat.S_ISDIR(info.st_mode) or not info.st_ino or not info.st_dev
                    or not hasattr(info, "st_file_attributes")):
                raise _Fallback()
            self.parents[key] = (path, info)
        return self.parents[key][1]

    def _names(self, path):
        self._parent(path)
        key = str(path)
        if key not in self.directories:
            if len(self.directories) >= self.max_directories:
                raise _Fallback()
            names = {}
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        if self.entries + len(names) >= self.max_entries or entry.name in names:
                            raise _Fallback()
                        # 只接受精确真实名；大小写、Unicode折叠及8.3别名全部交给旧路径实现。
                        names[entry.name] = entry.name
            except OSError:
                raise _Fallback() from None
            self.directories[key] = names
            self.entries += len(names)
        return self.directories[key]

    def target(self, relative, *, _return_key=False):
        if not self.active:
            raise KCEError("FORBIDDEN", "路径批次已失效")
        normalized = normalized_relative_path(relative)
        parts = tuple(part for part in normalized.split('/') if part not in ('', '.'))
        if not parts or parts[-1].lower() == '.md' or not parts[-1].lower().endswith('.md'):
            raise KCEError("FORBIDDEN", "只允许知识Markdown路径")
        try:
            current = str(self.root)
            for index, part in enumerate(parts):
                name = self._names(current).get(part)
                if name is None:
                    raise _Fallback()
                current = os.path.join(current, name)
                if index < len(parts)-1:
                    self._parent(current)
                else:
                    _metadata(current)
            path = Path(current)
            return (path, '/'.join(parts).casefold()) if _return_key else path
        except _Fallback:
            # 不把容量/名称能力回退变成忽略已经观察到的重解析反例。
            lexical = self.root / normalized
            for path in (lexical, *lexical.parents):
                _metadata(path, missing=True)
            return None

    def verify(self):
        if not self.active:
            raise KCEError("FORBIDDEN", "路径批次已失效")
        for key, (path, old) in self.parents.items():
            current = _metadata(path)
            if _identity(current) != _identity(old) or (key in self.directories and current.st_mtime_ns != old.st_mtime_ns):
                raise KCEError("CONFLICT", "完整路径边界内目录发生变化")

    def close(self):
        self.active = False
        self.parents.clear()
        self.directories.clear()


def make_read_path_pass(root, *, owner, context):
    if os.name != "nt":
        return None
    root = Path(root)
    try:
        for path in (root, *root.parents):
            _metadata(path)
        if str(root.resolve()) != str(root):
            return None  # 根拼写未规范化时保留旧完整解析，不猜Windows名称等价。
        return _WindowsReadPathPass(root, owner, context)
    except _Fallback:
        return None  # 文件身份不可核对或预算不足时，保留旧完整路径检查。
    except (OSError, ValueError, RuntimeError):
        raise KCEError("FORBIDDEN", "无法确认只读路径根") from None
