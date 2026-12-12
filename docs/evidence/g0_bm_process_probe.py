"""Observe native stdio handles and BM exits without replacing its streams."""
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
from pathlib import Path
import sys
import traceback

root = Path(__file__).resolve().parents[2]
label = sys.argv[1]
path = root / "docs/evidence" / ("G0-bm-process-" + label + ".jsonl")
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.GetFileType.argtypes = [wintypes.HANDLE]
kernel.GetFileType.restype = wintypes.DWORD
kernel.GetNamedPipeHandleStateW.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
def record(value):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value) + "\n")
handles = {}
for name in ["stdin", "stdout", "stderr"]:
    stream = getattr(sys, name)
    handle = msvcrt.get_osfhandle(stream.fileno())
    mode = wintypes.DWORD()
    ok = kernel.GetNamedPipeHandleStateW(handle, ctypes.byref(mode), None, None, None, None, 0)
    handles[name] = {"file_type": kernel.GetFileType(handle), "pipe_state_available": bool(ok),
                     "pipe_mode": mode.value if ok else None, "encoding": stream.encoding,
                     "buffer_type": type(stream.buffer).__name__}
record({"stage": "before_import", "handles": handles, "terminal_env": {k: os.environ.get(k) for k in
    ["TERM", "FORCE_COLOR", "NO_COLOR", "CLICOLOR", "CLICOLOR_FORCE", "PYTHONUTF8", "PYTHONIOENCODING"]}})
sys.argv = ["bm", "mcp", "--project", "main"]
try:
    from basic_memory.cli.main import app
    record({"stage": "before_app"})
    app()
except BaseException as error:
    record({"stage": "exit", "type": type(error).__name__, "message": str(error),
            "traceback": traceback.format_exc()})
    raise
