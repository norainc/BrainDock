"""测试专用串行官方CLI索引进程；不是模型工具或常驻服务。"""
raise SystemExit("Retired prototype: abnormal process-tree cleanup is not certified. See KCE-014-index-worker-retired-20261203.json")
import argparse
from contextlib import contextmanager
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import runpy
import sys
import threading
import time

if not sys.flags.isolated:
    raise SystemExit(3)
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI

parser = argparse.ArgumentParser()
parser.add_argument("--vault", required=True)
parser.add_argument("--runtime", required=True)
parser.add_argument("--instance", required=True)
args = parser.parse_args()
assert len(args.instance) == 32 and all(character in "0123456789abcdef" for character in args.instance)
vault, runtime = Path(args.vault), Path(args.runtime)
allowed = (ROOT / "runtime/kce014").resolve()
assert vault.is_absolute() and runtime.is_absolute()
assert vault.resolve().is_relative_to(allowed) and runtime.resolve().is_relative_to(allowed)
backend = BasicMemoryCLI(vault, runtime)
protocol_in = os.fdopen(os.dup(0), "r", encoding="utf-8")
protocol_out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)


def guard():
    if version("basic-memory") != "1.0.0":
        raise ValueError("version drift")
    _, environment, home = backend._command()
    from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS
    policy = Path(environment["BASIC_MEMORY_CONFIG_DIR"]) / ".bmignore"
    expected = ("\n".join(sorted(DEFAULT_IGNORE_PATTERNS | {".knowledge/", "inbox/"}))+"\n").encode()
    if policy.is_symlink() or policy.is_junction() or policy.read_bytes() != expected:
        raise ValueError("ignore drift")
    for key in ("BASIC_MEMORY_HOME", "BASIC_MEMORY_CONFIG_DIR", "HOME", "USERPROFILE"):
        if os.environ.get(key) != environment[key]:
            raise ValueError("profile drift")
    if Path.cwd() != home:
        raise ValueError("cwd drift")


def sync_native_standard_handles():
    if os.name == "nt":
        import ctypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.SetStdHandle.argtypes = (ctypes.c_ulong, ctypes.c_void_p)
        kernel.SetStdHandle.restype = ctypes.c_int
        for index, constant in ((0, -10), (1, -11), (2, -12)):
            if not kernel.SetStdHandle(constant & 0xffffffff, msvcrt.get_osfhandle(index)):
                raise OSError("cannot isolate standard handle")


@contextmanager
def captured_cli():
    """OS fd层封住CLI输入/输出；只增量摘要，原文不落盘。"""
    read_fd, write_fd = os.pipe()
    stats = dict(bytes=0, window_start=0, sha256=hashlib.sha256().hexdigest())
    digest = hashlib.sha256()
    def drain():
        try:
            while chunk := os.read(read_fd, 65536):
                stats["bytes"] += len(chunk)
                if stats["bytes"] > 256 * 1024 * 1024 or stats["bytes"]-stats["window_start"] > 4 * 1024 * 1024:
                    os._exit(75)
                digest.update(chunk)
                stats["sha256"] = digest.hexdigest()
        finally:
            os.close(read_fd)
    reader = threading.Thread(target=drain, name="kce014-cli-output", daemon=True)
    reader.start()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0)
        os.dup2(write_fd, 1)
        os.dup2(write_fd, 2)
        sync_native_standard_handles()
        yield stats
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        # 进程退出前也不恢复第三方到控制stdout，异步尾日志只能去devnull。
        with open(os.devnull, "r+b") as empty:
            for index in (0, 1, 2):
                os.dup2(empty.fileno(), index)
        sync_native_standard_handles()
        os.close(write_fd)
        reader.join(timeout=3)
        if reader.is_alive():
            os._exit(76)
        stats["sha256"] = digest.hexdigest()


def main():
    with captured_cli() as output:
        print(json.dumps(dict(stage="ready-for-index-commands", pid=os.getpid(), instance=args.instance)), file=protocol_out, flush=True)
        number = 0
        while line := protocol_in.readline(64):
            if line == "quit\n":
                print(json.dumps(dict(stage="closed", commands=number, instance=args.instance)), file=protocol_out, flush=True)
                return
            if line != "index\n":
                raise SystemExit(4)
            number += 1
            start = time.perf_counter()
            code = 1
            output["window_start"] = output["bytes"]
            try:
                guard()
                sys.argv = ["bm", "project", "index", "main"]
                runpy.run_module("basic_memory.cli.main", run_name="__main__", alter_sys=True)
                code = 0
            except SystemExit as error:
                code = 0 if error.code is None or (type(error.code) is int and error.code == 0) else 1
            except BaseException:
                code = 1
            print(json.dumps(dict(command="project index main", number=number, exit_code=code, instance=args.instance,
                elapsed_seconds=time.perf_counter()-start,
                diagnostic=dict(bytes=output["bytes"], sha256=output["sha256"], scope="cumulative drained through reply; no raw log"),
                remaining_threads=len(threading.enumerate()))), file=protocol_out, flush=True)
            if code:
                raise SystemExit(5)


if __name__ == "__main__":
    main()
