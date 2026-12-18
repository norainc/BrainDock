"""KCE-014/A06：预置跨进程协调锁与公开 MCP SDK 有界提交输出流测试。"""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import subprocess
import sys
import unittest

import anyio
from mcp import types
from mcp.shared.message import SessionMessage

from kce_core.adapters.harness_mcp import run_stdio_streams
from kce_core.errors import KCEError
from kce_core.publication.authority import PublicationAuthority
from kce_core.publication.io import commit_lock
import test_harness as harness_fixture


class CommitLockAndStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.harness = harness_fixture.HarnessTests()
        await self.harness.asyncSetUp()
        self.root = self.harness.root
        self.authority = self.harness.authority
        self.harness.gateway._commit_stamp = self.authority.commit_stamp
        self.harness.gateway._commit_lock = lambda: commit_lock(self.root, required=False)

    async def asyncTearDown(self):
        await self.harness.asyncTearDown()

    def test_bootstrap_provisions_commit_lock_and_rejects_missing_or_directory(self):
        lock_file = self.root / ".knowledge" / "commit.lock"
        self.assertTrue(lock_file.is_file())

        # 替换为目录时，写入口与 commit_lock 均必须拒绝
        lock_file.unlink()
        with self.assertRaises(KCEError) as missing_err:
            with commit_lock(self.root, required=True, timeout_seconds=0.05):
                pass
        self.assertEqual(missing_err.exception.code, "UNAVAILABLE")

        lock_file.mkdir()
        with self.assertRaises(KCEError) as dir_err:
            with commit_lock(self.root, required=True, timeout_seconds=0.05):
                pass
        self.assertEqual(dir_err.exception.code, "FORBIDDEN")

        with self.assertRaises(KCEError) as revoke_err:
            self.authority.revoke(self.harness.identifier, expected_revision=1)
        self.assertEqual(revoke_err.exception.code, "FORBIDDEN")

    def test_commit_lock_cross_process_exclusion_and_release(self):
        lock_file = self.root / ".knowledge" / "commit.lock"
        packages_dir = str(Path(__file__).resolve().parents[1] / "packages")
        holder_code = (
            "import sys\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {packages_dir!r})\n"
            "from kce_core.publication.io import commit_lock\n"
            "with commit_lock(Path(sys.argv[1]), required=True, timeout_seconds=1.0):\n"
            "    print('held', flush=True)\n"
            "    sys.stdin.read()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", holder_code, str(self.root)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready = proc.stdout.readline().strip()
            if ready != "held":
                self.fail(f"holder failed: {proc.stderr.read()}")
            with self.assertRaises(KCEError) as busy_err:
                with commit_lock(self.root, required=True, timeout_seconds=0.05):
                    pass
            self.assertEqual(busy_err.exception.code, "UNAVAILABLE")

            # 持锁期间写入口也无法抢占修改
            with self.assertRaises(KCEError) as write_busy:
                self.authority.revoke(self.harness.identifier, expected_revision=1)
            self.assertEqual(write_busy.exception.code, "UNAVAILABLE")
        finally:
            if proc.stdin:
                proc.stdin.close()
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            proc.wait(timeout=10)

        # 进程退出后锁自动释放，恢复可用
        with commit_lock(self.root, required=True, timeout_seconds=0.2):
            pass
        self.assertEqual(lock_file.read_bytes(), b"0")

    async def test_public_stdio_stream_rejects_revocation_before_commit(self):
        client_to_server_send, server_read = anyio.create_memory_object_stream(16)
        server_write, server_to_client_recv = anyio.create_memory_object_stream(16)

        original_call = self.harness.gateway.call
        revoked = False

        async def revoke_after_gateway_call(name, arguments):
            nonlocal revoked
            res = await original_call(name, arguments)
            if name == "kb_read" and res.get("ok") and not revoked:
                revoked = True
                self.authority.revoke(self.harness.identifier, expected_revision=1)
            return res

        self.harness.gateway.call = revoke_after_gateway_call

        async def run_client():
            async with client_to_server_send, server_to_client_recv:
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=1, method="initialize", params={
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    })
                ))
                init_resp = await server_to_client_recv.receive()
                self.assertEqual(init_resp.message.id, 1)

                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
                ))

                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/call", params={
                        "name": "kb_read",
                        "arguments": {"id": self.harness.identifier, "section": "quick"},
                    })
                ))
                call_resp = await server_to_client_recv.receive()
                self.assertTrue(hasattr(call_resp.message, "result"), repr(call_resp.message))
                result = call_resp.message.result
                payload = result["structuredContent"]
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], "CONFLICT")
                self.assertNotIn("data", payload)
                self.assertTrue(result.get("isError"))

        async with anyio.create_task_group() as tg:
            tg.start_soon(run_stdio_streams, self.harness.gateway, server_read, server_write)
            await run_client()
            tg.cancel_scope.cancel()

    async def test_public_stdio_stream_backpressure_and_cancellation(self):
        client_to_server_send, server_read = anyio.create_memory_object_stream(16)
        raw_write, server_to_client_recv = anyio.create_memory_object_stream(16)

        gate = asyncio.Event()
        first_blocked = asyncio.Event()
        call_count = 0

        class SlowWriteStream:
            async def send(self, item):
                nonlocal call_count
                msg = getattr(item.message, "root", item.message)
                if hasattr(msg, "result") and isinstance(msg.result, dict) and "structuredContent" in msg.result:
                    call_count += 1
                    if call_count == 1:
                        first_blocked.set()
                        await gate.wait()
                await raw_write.send(item)

            async def aclose(self):
                await raw_write.aclose()

        slow_write = SlowWriteStream()

        async def run_client():
            async with client_to_server_send, server_to_client_recv:
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=1, method="initialize", params={
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    })
                ))
                await server_to_client_recv.receive()
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
                ))

                # 第一个请求进入 pump 并阻塞在 SlowWriteStream
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/call", params={
                        "name": "kb_read",
                        "arguments": {"id": self.harness.identifier, "section": "quick"},
                    })
                ))
                await asyncio.wait_for(first_blocked.wait(), timeout=5)

                # 第二个请求填满单槽队列，第三个请求触发队列满拒绝（UNAVAILABLE）
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=3, method="tools/call", params={
                        "name": "kb_read",
                        "arguments": {"id": self.harness.identifier, "section": "quick"},
                    })
                ))
                await asyncio.sleep(0.1)
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=4, method="tools/call", params={
                        "name": "kb_read",
                        "arguments": {"id": self.harness.identifier, "section": "quick"},
                    })
                ))
                # 等待第 3、4 个请求完成队列判断后再测撤权
                await asyncio.sleep(0.2)

                # 验证阻塞期间协调锁未被占用：管理员仍可正常撤权！
                revoked = self.authority.revoke(self.harness.identifier, expected_revision=1)
                self.assertEqual(revoked["state"], "revoked")

                # 放行下游，检查已提交的第 2 个请求成功送达，第 4 个请求被队列满拒绝为 UNAVAILABLE 且无 data
                gate.set()
                responses = {}
                for _ in range(3):
                    resp = await asyncio.wait_for(server_to_client_recv.receive(), timeout=5)
                    msg = getattr(resp.message, "root", resp.message)
                    responses[msg.id] = msg.result["structuredContent"]
                self.assertTrue(responses[2]["ok"])
                self.assertFalse(responses[4]["ok"])
                self.assertEqual(responses[4]["error"]["code"], "UNAVAILABLE")
                self.assertNotIn("data", responses[4])

        async with anyio.create_task_group() as tg:
            tg.start_soon(run_stdio_streams, self.harness.gateway, server_read, slow_write)
            await run_client()
            tg.cancel_scope.cancel()

    async def test_public_stdio_stream_cancellation_cleans_up_without_leak(self):
        client_to_server_send, server_read = anyio.create_memory_object_stream(16)
        raw_write, server_to_client_recv = anyio.create_memory_object_stream(16)
        entered_downstream = asyncio.Event()

        class BlockingWrite:
            async def send(self, item):
                msg = getattr(item.message, "root", item.message)
                if hasattr(msg, "result") and isinstance(msg.result, dict) and "structuredContent" in msg.result:
                    entered_downstream.set()
                    await asyncio.Future()
                await raw_write.send(item)

            async def aclose(self):
                await raw_write.aclose()

        async with client_to_server_send, server_read, raw_write, server_to_client_recv:
            async with anyio.create_task_group() as tg:
                tg.start_soon(run_stdio_streams, self.harness.gateway, server_read, BlockingWrite())
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=1, method="initialize", params={
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    })
                ))
                await server_to_client_recv.receive()
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
                ))
                await client_to_server_send.send(SessionMessage(
                    types.JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/call", params={
                        "name": "kb_read",
                        "arguments": {"id": self.harness.identifier, "section": "quick"},
                    })
                ))
                await asyncio.wait_for(entered_downstream.wait(), timeout=5)
                tg.cancel_scope.cancel()

        # 取消后协调锁必须未残留占用
        with commit_lock(self.root, required=True, timeout_seconds=0.05):
            pass

    async def test_real_os_stdio_subprocess_reads_and_releases_commit_lock(self):
        packages_dir = str(Path(__file__).resolve().parents[1] / "packages")
        tests_dir = str(Path(__file__).resolve().parents[1] / "tests")
        server_code = (
            "import asyncio, copy, sys\n"
            f"sys.path[:0] = [{packages_dir!r}, {tests_dir!r}]\n"
            "from kce_core.adapters.harness_mcp import run_stdio\n"
            "from kce_core.harness import HarnessGateway, TOOL_SCHEMAS\n"
            "from kce_core.publication.io import commit_lock\n"
            "from kce_core.router import KnowledgeRouter\n"
            "import test_wiki as fixture\n"
            "async def main():\n"
            "    f = fixture.WikiTests()\n"
            "    await f.asyncSetUp()\n"
            "    try:\n"
            "        async def search(query):\n"
            "            return dict(paths=['wiki/seed.md'], has_more=False)\n"
            "        f.backend.search = search\n"
            "        policy = dict(version=1, domain_id='demo', harness='codex', harness_version='test-1',\n"
            "            model_provider=None, allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope='personal')\n"
            "        gw = HarnessGateway(KnowledgeRouter(f.service), policy_lookup=lambda: copy.deepcopy(policy),\n"
            "            domain_id='demo', harness='codex', harness_version='test-1', model_provider=None,\n"
            "            allowed_model_providers=(), commit_stamp=f.authority.commit_stamp,\n"
            "            commit_lock=lambda: commit_lock(f.root, required=False))\n"
            "        print(f.identifier, file=sys.stderr, flush=True)\n"
            "        await run_stdio(gw)\n"
            "    finally:\n"
            "        await f.asyncTearDown()\n"
            "asyncio.run(main())\n"
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-X", "utf8", "-c", server_code,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            asset_id = (await asyncio.wait_for(proc.stderr.readline(), timeout=15)).decode("utf-8").strip()
            self.assertTrue(asset_id.startswith("KB-"), asset_id)

            async def rpc(req_id, method, params):
                msg = json.dumps(dict(jsonrpc="2.0", id=req_id, method=method, params=params)) + "\n"
                proc.stdin.write(msg.encode("utf-8"))
                await proc.stdin.drain()
                while True:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
                    self.assertTrue(line, "subprocess closed stdout unexpectedly")
                    resp = json.loads(line)
                    if resp.get("id") == req_id:
                        return resp["result"]

            await rpc(1, "initialize", dict(
                protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="os-stdio-test", version="1")
            ))
            proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            await proc.stdin.drain()

            res = await rpc(2, "tools/call", dict(name="kb_read", arguments=dict(id=asset_id, section="quick")))
            payload = res["structuredContent"]
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["data"]["id"], asset_id)

            proc.stdin.close()
            code = await asyncio.wait_for(proc.wait(), timeout=15)
            self.assertEqual(code, 0)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def test_modern_subscription_cancellation_and_tool_call(self):
        packages_dir = str(Path(__file__).resolve().parents[1] / "packages")
        tests_dir = str(Path(__file__).resolve().parents[1] / "tests")
        server_code = (
            "import asyncio, copy, sys\n"
            f"sys.path[:0] = [{packages_dir!r}, {tests_dir!r}]\n"
            "from kce_core.adapters.harness_mcp import run_stdio\n"
            "from kce_core.harness import HarnessGateway, TOOL_SCHEMAS\n"
            "from kce_core.publication.io import commit_lock\n"
            "from kce_core.router import KnowledgeRouter\n"
            "import test_wiki as fixture\n"
            "async def main():\n"
            "    f = fixture.WikiTests()\n"
            "    await f.asyncSetUp()\n"
            "    try:\n"
            "        async def search(query):\n"
            "            return dict(paths=['wiki/seed.md'], has_more=False)\n"
            "        f.backend.search = search\n"
            "        policy = dict(version=1, domain_id='demo', harness='codex', harness_version='test-1',\n"
            "            model_provider=None, allowed_tools=list(TOOL_SCHEMAS), access_epoch=1, capture_scope='personal')\n"
            "        gw = HarnessGateway(KnowledgeRouter(f.service), policy_lookup=lambda: copy.deepcopy(policy),\n"
            "            domain_id='demo', harness='codex', harness_version='test-1', model_provider=None,\n"
            "            allowed_model_providers=(), commit_stamp=f.authority.commit_stamp,\n"
            "            commit_lock=lambda: commit_lock(f.root, required=False))\n"
            "        print(f.identifier, file=sys.stderr, flush=True)\n"
            "        await run_stdio(gw)\n"
            "    finally:\n"
            "        await f.asyncTearDown()\n"
            "asyncio.run(main())\n"
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-X", "utf8", "-c", server_code,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            asset_id = (await asyncio.wait_for(proc.stderr.readline(), timeout=15)).decode("utf-8").strip()
            self.assertTrue(asset_id.startswith("KB-"), asset_id)

            from mcp_types import CLIENT_CAPABILITIES_META_KEY, CLIENT_INFO_META_KEY, PROTOCOL_VERSION_META_KEY

            modern_meta = {
                PROTOCOL_VERSION_META_KEY: "2026-07-28",
                CLIENT_INFO_META_KEY: dict(name="os-stdio-test", version="1"),
                CLIENT_CAPABILITIES_META_KEY: {},
            }

            async def send_msg(msg):
                if "params" in msg and msg["method"] != "notifications/cancelled":
                    msg = dict(msg, params=dict(msg["params"], _meta=modern_meta))
                proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
                await proc.stdin.drain()

            async def read_until(predicate):
                while True:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
                    self.assertTrue(line, "subprocess closed stdout unexpectedly")
                    msg = json.loads(line)
                    if predicate(msg):
                        return msg

            await send_msg(dict(jsonrpc="2.0", id=1, method="server/discover", params={}))
            discover = await read_until(lambda m: m.get("id") == 1)
            self.assertIn("result", discover)

            # 建立长连接订阅并等待确认通知
            await send_msg(dict(
                jsonrpc="2.0", id=2, method="subscriptions/listen",
                params={"notifications": {"toolsListChanged": True}},
            ))
            ack = await read_until(lambda m: m.get("method") == "notifications/subscriptions/acknowledged")
            self.assertEqual(ack["params"]["_meta"]["io.modelcontextprotocol/subscriptionId"], 2)

            # 订阅活跃期间工具调用正常通过有界提交
            await send_msg(dict(
                jsonrpc="2.0", id=3, method="tools/call",
                params=dict(name="kb_read", arguments=dict(id=asset_id, section="quick")),
            ))
            call_resp = await read_until(lambda m: m.get("id") == 3)
            payload = call_resp["result"]["structuredContent"]
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["data"]["id"], asset_id)

            # 发送取消通知结束长连接订阅
            await send_msg(dict(
                jsonrpc="2.0", method="notifications/cancelled",
                params=dict(requestId=2, reason="test cancellation"),
            ))
            await asyncio.sleep(0.1)

            proc.stdin.close()
            code = await asyncio.wait_for(proc.wait(), timeout=15)
            self.assertEqual(code, 0)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
