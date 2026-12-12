"""仅供本轮受信验收脚本操作专属索引子进程；未知结果停止，不重试。"""
import asyncio
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.errors import KCEError


class IndexWorker:
    def __init__(self, backend, *, timeout=600):
        raise KCEError("UNSUPPORTED", "实验索引进程已禁用；异常进程树关闭未认证，改用已审SDK公开索引接口")
        self.backend, self.timeout = backend, timeout
        self.process, self.number, self.failed = None, 0, False
        self.records = []
        self.instance = uuid4().hex
        self.worker_pid = None

    async def _reply(self, timeout):
        raw = await asyncio.wait_for(self.process.stdout.readline(), timeout)
        if not raw or len(raw) > 4096:
            raise KCEError("UNAVAILABLE", "索引进程协议不可用，结果未知")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise KCEError("UNAVAILABLE", "索引进程协议无效，结果未知") from None
        if not isinstance(result, dict):
            raise KCEError("UNAVAILABLE", "索引进程协议无效，结果未知")
        return result

    async def stop(self):
        if self.process is None or self.process.returncode is not None:
            return
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec("taskkill", "/PID", str(self.process.pid), "/T", "/F",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            await asyncio.wait_for(killer.wait(), 10)
        else:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        await asyncio.wait_for(self.process.wait(), 10)

    async def __aenter__(self):
        _, environment, home = self.backend._command()
        options = dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else dict(start_new_session=True)
        self.process = await asyncio.create_subprocess_exec(sys.executable, "-I", "-X", "utf8",
            str(ROOT / "docs/evidence/kce014_index_worker.py"), "--vault", str(self.backend.vault.absolute()),
            "--runtime", str(self.backend.runtime.absolute()), "--instance", self.instance, env=environment, cwd=home,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=8192, **options)
        try:
            reply = await self._reply(15)
            if (reply.get("stage") != "ready-for-index-commands" or reply.get("instance") != self.instance
                    or type(reply.get("pid")) is not int or reply["pid"] <= 0):
                raise KCEError("UNAVAILABLE", "专属索引进程未就绪")
            # Windows venv启动器可拥有与实际Python不同的PID；身份绑定专属pipe和实例标记。
            self.worker_pid = reply["pid"]
            return self
        except BaseException:
            self.failed = True
            await self.stop()
            raise

    async def index(self):
        if self.failed or self.process is None or self.process.returncode is not None:
            raise KCEError("UNAVAILABLE", "索引进程已停止，不重试未知结果")
        try:
            self.process.stdin.write(b"index\n")
            await self.process.stdin.drain()
            result = await self._reply(self.timeout)
            self.number += 1
            if (result.get("command") != "project index main" or result.get("number") != self.number
                    or result.get("instance") != self.instance
                    or type(result.get("exit_code")) is not int or result["exit_code"] != 0
                    or not re.fullmatch(r"[0-9a-f]{64}", result.get("diagnostic", {}).get("sha256", ""))):
                raise KCEError("UNAVAILABLE", "官方索引未确认成功，不重试")
            self.records.append(result)
        except BaseException as error:
            self.failed = True
            await self.stop()
            if isinstance(error, asyncio.CancelledError):
                raise
            raise KCEError("UNAVAILABLE", "索引结果未知，保留现场且不重试") from None

    async def __aexit__(self, kind, value, traceback):
        try:
            if not self.failed and self.process.returncode is None:
                self.process.stdin.write(b"quit\n")
                await self.process.stdin.drain()
                result = await self._reply(10)
                if result != dict(stage="closed", commands=self.number, instance=self.instance):
                    raise KCEError("UNAVAILABLE", "索引进程未正常结束")
                if await asyncio.wait_for(self.process.wait(), 10) != 0:
                    raise KCEError("UNAVAILABLE", "索引进程退出失败")
        finally:
            await self.stop()
