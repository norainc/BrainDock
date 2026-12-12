"""取真实 OS 身份生成域内指纹，不使用 USER/USERNAME 环境变量。"""
import hashlib
import os
from pathlib import Path
import re
import subprocess

from ..errors import KCEError


def current_principal(domain_id: str) -> str:
    try:
        if os.name == "nt":
            import ctypes
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
            if not 0 < length < len(buffer):
                raise OSError()
            executable = Path(buffer.value) / "whoami.exe"
            result = subprocess.run([str(executable), "/user", "/fo", "csv", "/nh"],
                                    capture_output=True, timeout=5)
            identifiers = re.findall(rb"S-1-[0-9-]+", result.stdout)
            if result.returncode or len(identifiers) != 1:
                raise OSError()
            identity = "windows:" + identifiers[0].decode("ascii")
        else:
            identity = "posix:" + str(os.geteuid())
        return "os-" + hashlib.sha256((domain_id + "\0" + identity).encode("utf-8")).hexdigest()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise KCEError("UNAVAILABLE", "无法核验当前 OS 身份") from None
