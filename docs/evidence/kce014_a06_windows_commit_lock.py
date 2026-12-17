"""验证 Windows 只读句柄的协调锁，使用独立进程和合成文件。"""

from concurrent.futures import ThreadPoolExecutor
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]


def lock(stream):
    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)


def try_lock(path):
    with path.open('rb') as stream:
        try:
            lock(stream)
        except PermissionError:
            return False
        return True


def worker(path):
    with path.open('rb') as stream:
        lock(stream)
        print(os.getpid(), flush=True)
        # 仅在父进程不再持有管道时自然退出。
        sys.stdin.read()


def probe():
    with TemporaryDirectory(dir=ROOT / 'runtime') as directory:
        path = Path(directory) / 'commit.lock'
        path.write_bytes(b'0')
        with path.open('rb') as stream:
            assert not stream.writable()

        command = [sys.executable, '-I', '-X', 'utf8', __file__]
        with path.open('rb') as parent:
            lock(parent)
            child = subprocess.run([*command, '--try', str(path)], capture_output=True,
                                   text=True, check=True, timeout=20)
            while_held = json.loads(child.stdout)
            assert while_held['pid'] != os.getpid() and while_held['acquired'] is False
            msvcrt.locking(parent.fileno(), msvcrt.LK_UNLCK, 1)
        child = subprocess.run([*command, '--try', str(path)], capture_output=True,
                               text=True, check=True, timeout=20)
        assert json.loads(child.stdout)['acquired'] is True

        with subprocess.Popen([*command, '--hold', str(path)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as holder:
            # 等待持锁者发出就绪信号。
            with ThreadPoolExecutor(max_workers=1) as executor:
                pending = executor.submit(holder.stdout.readline)
                try:
                    announced_pid = int(pending.result(timeout=20))
                    assert announced_pid != os.getpid() and not try_lock(path)
                finally:
                    if holder.poll() is None:
                        holder.kill()
                    holder.wait(timeout=20)
        assert try_lock(path) and path.read_bytes() == b'0'

    print(json.dumps(dict(result='pass', cross_process_exclusion=True, reacquire_after_release=True,
                          reacquire_after_process_exit=True, unchanged_lock_file=True,
                          scope='Windows local file, two processes with the same OS identity, read-only handles')))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--try':
        print(json.dumps(dict(pid=os.getpid(), acquired=try_lock(Path(sys.argv[2])))))
    elif len(sys.argv) == 3 and sys.argv[1] == '--hold':
        worker(Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        probe()
    else:
        raise SystemExit(2)
