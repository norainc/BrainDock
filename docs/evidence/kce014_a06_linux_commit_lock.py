"""在断网一次性容器验证双 UID 使用预置只读文件协调提交。"""

import fcntl
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory


READER = 10002
PUBLISHER = 10003


def attempt(stream):
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def worker(mode, path):
    try:
        with path.open('r+b'):
            raise AssertionError('协调文件可写')
    except PermissionError:
        pass
    # 同目录改名必须被拒绝，否则两个进程可锁住不同文件。
    try:
        path.rename(path.with_suffix('.moved'))
    except PermissionError:
        pass
    else:
        raise AssertionError('协调文件可替换')
    with path.open('rb') as stream:
        acquired = attempt(stream)
        inode = os.fstat(stream.fileno()).st_ino
        print(json.dumps(dict(uid=os.geteuid(), acquired=acquired, inode=inode)), flush=True)
        if mode == 'hold':
            assert acquired
            sys.stdin.read()


def probe():
    assert os.geteuid() == 0
    with TemporaryDirectory(dir='/tmp') as directory:
        base = Path(directory)
        base.chmod(0o755)
        path = base / 'commit.lock'
        path.write_bytes(b'0')
        path.chmod(0o444)
        inode = path.stat().st_ino
        command = [sys.executable, '-I', __file__]

        def inspect(uid):
            result = subprocess.run([*command, 'try', str(path)], user=uid, group=uid, extra_groups=[],
                                    text=True, capture_output=True, check=True, timeout=20)
            row = json.loads(result.stdout)
            assert row['uid'] == uid and row['inode'] == inode
            return row['acquired']

        for owner, contender in ((READER, PUBLISHER), (PUBLISHER, READER)):
            with subprocess.Popen([*command, 'hold', str(path)], user=owner, group=owner, extra_groups=[],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as holder:
                try:
                    ready, _, _ = select.select([holder.stdout], [], [], 20)
                    assert ready
                    row = json.loads(holder.stdout.readline())
                    assert row == dict(uid=owner, acquired=True, inode=inode)
                    assert not inspect(contender)
                finally:
                    if holder.poll() is None:
                        holder.kill()
                    holder.wait(timeout=20)
            assert inspect(contender)

        assert path.read_bytes() == b'0' and path.stat().st_ino == inode
    print(json.dumps(dict(result='pass', reader_uid=READER, publisher_uid=PUBLISHER,
                          mutual_exclusion=True, replacement_refused=True,
                          reacquire_after_process_exit=True, unchanged_lock_file=True)))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] in {'try', 'hold'}:
        worker(sys.argv[1], Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        probe()
    else:
        raise SystemExit(2)
