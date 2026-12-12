"""新stdlib子进程验证真实身份句柄；不调用KCE/BM/模型，不终止旧进程。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from kce014_worker_identity import bind_owned_worker, WorkerQuery


def main():
    root = Path(__file__).resolve().parents[2]
    base = root / 'runtime/kce014/worker-identity-check-second-20261208'
    base.mkdir(exist_ok=False)
    ready, release = base / 'pid.txt', base / 'release'
    code = ("import os,time; from pathlib import Path\n"
        + "p=Path(" + repr(str(ready)) + ")\n"
        + "with p.open('x') as f: f.write(str(os.getpid()))\n"
        + "r=Path(" + repr(str(release)) + "); start=time.monotonic()\n"
        + "while not r.exists() and time.monotonic()-start<20: time.sleep(0.01)\n")
    env = {k: v for k, v in os.environ.items() if k.upper() in
        {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}}
    process = subprocess.Popen([sys.executable, '-I', '-c', code], cwd=root, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    query, checks, records = None, {}, []
    try:
        unavailable = object.__new__(WorkerQuery)
        unavailable.handle = 1
        unavailable.kernel = SimpleNamespace(GetExitCodeProcess=lambda *args: False)
        checks['failed_status_query_is_neither_active_nor_exited'] = not unavailable.alive() and not unavailable.exited()
        started = time.monotonic()
        while not ready.exists():
            if process.poll() is not None or time.monotonic() - started > 5:
                raise RuntimeError('diagnostic child not ready')
            time.sleep(0.02)
        pid = int(ready.read_text())
        try:
            bind_owned_worker(process, process.pid, sys._base_executable, cwd=root, env=env, records=records)
        except ValueError:
            checks['launcher_cannot_impersonate_worker'] = True
        else:
            checks['launcher_cannot_impersonate_worker'] = False
        query, identity = bind_owned_worker(process, pid, sys._base_executable, cwd=root, env=env, records=records)
        checks['actual_owned_child_image_and_parent'] = identity['worker_pid'] == pid and identity['launcher_pid'] == process.pid
        checks['real_worker_handle_reports_active'] = query.alive()
        try:
            bind_owned_worker(SimpleNamespace(pid=os.getpid(), poll=lambda: None), pid, sys._base_executable,
                cwd=root, env=env, records=records)
        except ValueError:
            checks['same_python_wrong_parent_refused'] = True
        else:
            checks['same_python_wrong_parent_refused'] = False
    finally:
        with release.open('x') as file:
            file.write('release')
        process.wait(timeout=10)
        checks['actual_launcher_exited_zero'] = process.returncode == 0
        checks['actual_worker_handle_reports_exited'] = query is not None and query.exited()
        checks['query_handle_closed'] = query is None or query.close()
        with (base / 'result.json').open('x', encoding='utf-8') as file:
            json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()), identity_queries=records),
                file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert all(checks.values())


if __name__ == '__main__':
    main()
