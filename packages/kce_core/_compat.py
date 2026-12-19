"""跨 Python 版本（3.10+）兼容辅助；不降低任何路径安全防线。"""
import os
from pathlib import Path
import stat


def is_junction(path: Path) -> bool:
    """兼容 Python 3.10 / 3.11 / 3.12+ 的 Windows 目录联接点（junction）检测。"""
    checker = getattr(path, "is_junction", None)
    if checker is not None:
        return bool(checker())
    if os.name != "nt":
        return False
    try:
        info = os.lstat(path)
    except OSError:
        return False
    reparse_tag = getattr(info, "st_reparse_tag", 0)
    mount_point = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    if reparse_tag == mount_point:
        return True
    attrs = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attrs & reparse_flag) and not stat.S_ISLNK(info.st_mode)
