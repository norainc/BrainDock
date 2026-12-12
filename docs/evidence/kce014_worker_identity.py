"""验收限定Windows venv redirector：只读核父子关系并持有真实worker句柄。"""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess

from kce014_mode_wire import run_native_process


class WorkerQuery:
    def __init__(self, pid):
        if os.name != 'nt' or type(pid) is not int or pid <= 0:
            raise ValueError('unsupported worker process identity')
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        self.kernel.GetExitCodeProcess.restype = wintypes.BOOL
        self.kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
            wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        self.kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = self.kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION；无写/终止权。
        if not self.handle:
            raise ValueError('worker query handle unavailable')
        self.pid = pid
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not self.kernel.QueryFullProcessImageNameW(self.handle, 0, buffer, ctypes.byref(size)):
                raise ValueError('worker image query unavailable')
            self.image = Path(buffer.value).resolve()
        except Exception:
            self.close()
            raise

    def status(self):
        code = wintypes.DWORD()
        if not self.handle or not self.kernel.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            return None  # 查询失败不是已经退出。
        return code.value

    def alive(self):
        return self.status() == 259

    def exited(self):
        code = self.status()
        return code is not None and code != 259

    def close(self):
        if not self.handle:
            return True
        ok = bool(self.kernel.CloseHandle(self.handle))
        if ok:
            self.handle = None
        return ok


def bind_owned_worker(launcher, reported_pid, base_executable, *, cwd, env, records):
    # 当前统一环境已实证为双PID redirector；不把launcher或任意同名Python当实际worker。
    if type(reported_pid) is not int or reported_pid == launcher.pid:
        raise ValueError('expected distinct venv child worker')
    query = WorkerQuery(reported_pid)
    try:
        if not query.alive() or query.image != Path(base_executable).resolve():
            raise ValueError('unexpected actual worker image or exit')
        query.kernel.GetSystemDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
        query.kernel.GetSystemDirectoryW.restype = wintypes.UINT
        directory = ctypes.create_unicode_buffer(32768)
        length = query.kernel.GetSystemDirectoryW(directory, len(directory))
        if not 0 < length < len(directory):
            raise ValueError('trusted system directory unavailable')
        powershell = Path(directory.value) / 'WindowsPowerShell/v1.0/powershell.exe'
        script = ("Get-CimInstance Win32_Process -Filter 'ParentProcessId = " + str(int(launcher.pid))
            + "' | Select-Object ProcessId,ParentProcessId,ExecutablePath | ConvertTo-Json -Compress")
        command = [str(powershell), '-NoProfile', '-NonInteractive', '-Command', script]
        system_env = dict(env, PSModulePath=str(powershell.parent / 'Modules'))
        def hidden(*args, **kwargs):
            return subprocess.Popen(*args, **kwargs, creationflags=subprocess.CREATE_NO_WINDOW)
        result = run_native_process(command, cwd, system_env, timeout_seconds=10, popen_factory=hidden)
        stdout = result.pop('stdout')
        records.append(dict(command=command, **result, system_module_path=system_env['PSModulePath'],
            stdout=stdout.decode('utf-8-sig', errors='replace')))
        if (result['continue_allowed'] is not True or result['root_reaped'] is not True
                or result['pipe_eof'] is not True or result['exit_code'] != 0):
            raise ValueError('owned child relationship query incomplete')
        rows = json.loads(stdout.decode('utf-8-sig'))
        rows = rows if isinstance(rows, list) else [rows]
        matches = [row for row in rows if row['ProcessId'] == reported_pid
            and row['ParentProcessId'] == launcher.pid
            and Path(row['ExecutablePath']).resolve() == query.image]
        if len(matches) != 1 or not query.alive() or launcher.poll() is not None:
            raise ValueError('actual Python worker is not the live owned child')
        return query, dict(mode='verified_windows_venv_redirector_child', launcher_pid=launcher.pid,
            worker_pid=reported_pid, image=str(query.image), relationship=matches[0])
    except Exception:
        query.close()
        raise
