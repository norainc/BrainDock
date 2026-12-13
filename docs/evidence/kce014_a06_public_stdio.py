"""固定 SDK 公开低层与原适配的合成 stdio 对照。"""
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.harness_mcp import make_server, run_stdio
from kce_core.harness import TOOL_SCHEMAS
from mcp_types import CLIENT_CAPABILITIES_META_KEY, CLIENT_INFO_META_KEY, PROTOCOL_VERSION_META_KEY
from mcp.shared.exceptions import MCPError


class Gateway:
    def tools(self):
        return TOOL_SCHEMAS

    async def call(self, name, arguments):
        if name == "protocol-error":
            raise MCPError(code=-32602, message="Synthetic protocol rejection")
        if name == "raise":
            raise RuntimeError("SYNTHETIC_PRIVATE_PATH")
        if name not in TOOL_SCHEMAS:
            return dict(ok=False, error=dict(code="UNSUPPORTED"), untrusted_data=True)
        if arguments.get("deny"):
            return dict(ok=False, error=dict(code="FORBIDDEN"), untrusted_data=True)
        return dict(ok=True, data=dict(marker="synthetic"), untrusted_data=True)


async def serve(mode):
    if mode == "old":
        await make_server(Gateway()).run_stdio_async()
    else:
        await run_stdio(Gateway())


async def observe(mode, modern=False):
    process = await asyncio.create_subprocess_exec(sys.executable, "-I", "-X", "utf8", __file__, "--serve", mode,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    errors = asyncio.create_task(process.stderr.read())
    results = []
    request_id = 0
    async def request(method, params):
        nonlocal request_id
        request_id += 1
        if modern:
            params = params | {"_meta": {PROTOCOL_VERSION_META_KEY: "2026-07-28",
                CLIENT_INFO_META_KEY: dict(name="probe", version="1"), CLIENT_CAPABILITIES_META_KEY: {}}}
        message = dict(jsonrpc="2.0", id=request_id, method=method, params=params)
        process.stdin.write((json.dumps(message) + "\n").encode())
        await process.stdin.drain()
        async with asyncio.timeout(60):
            while True:
                raw = await process.stdout.readline()
                assert raw
                payload = json.loads(raw)
                if payload.get("id") == request_id:
                    payload.pop("id")
                    results.append(payload)
                    return payload
    try:
        if modern:
            await request("server/discover", {})
            await request("tools/list", {})
            for name, args in (("kb_search", {}), ("kb_read", {"deny": True}), ("protocol-error", {})):
                await request("tools/call", dict(name=name, arguments=args))
            await request("resources/list", {})
            await request("prompts/list", {})
            await request("subscriptions/listen", {})
            process.stdin.close()
            assert await asyncio.wait_for(process.wait(), 30) == 0
            await errors
            return results
        await request("initialize", dict(protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="probe", version="1")))
        process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        await process.stdin.drain()
        for method in ("tools/list", "resources/list", "resources/templates/list", "prompts/list"):
            await request(method, {})
        for name, args in (("kb_search", {}), ("kb_read", {"deny": True}), ("publish", {}), ("raise", {})):
            await request("tools/call", dict(name=name, arguments=args))
        await request("resources/read", dict(uri="file:///synthetic"))
        await request("prompts/get", dict(name="synthetic"))
        await request("tools/call", {})
        process.stdin.close()
        assert await asyncio.wait_for(process.wait(), 30) == 0
        await errors
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if not errors.done():
            errors.cancel()
    return results


async def main():
    if sys.argv[1:] == ["--modern"]:
        old, new = await observe("old", modern=True), await observe("new", modern=True)
        assert len(old) == len(new) == 8
        for index in range(8):
            assert old[index] == new[index], (index, old[index], new[index])
        for index in (2, 3):
            result = new[index]["result"]
            assert result["structuredContent"] == json.loads(result["content"][0]["text"])
        assert new[2]["result"]["structuredContent"]["ok"]
        assert new[3]["result"]["structuredContent"]["error"]["code"] == "FORBIDDEN"
        assert new[4]["error"]["code"] == -32602
        assert new[5]["result"]["resources"] == []
        assert new[6]["result"]["prompts"] == []
        assert new[7]["error"]["code"] == -32602
        print(json.dumps(dict(result="pass", protocol="2026-07-28", observations=8,
            exact_matches=8, explicit_mcp_error=True, malformed_subscription_refused=True, child_exit_codes=[0, 0])))
        return
    old, new = await observe("old"), await observe("new")
    assert len(old) == len(new) == 12
    for index in range(8):
        assert old[index] == new[index], (index, old[index], new[index])
    for index in (9, 10, 11):
        assert old[index]["error"]["code"] == new[index]["error"]["code"], (index, old[index], new[index])
    assert new[8]["result"]["isError"] and "SYNTHETIC_PRIVATE_PATH" not in json.dumps(new[8])
    assert new[0]["result"]["protocolVersion"] == "2025-11-25"
    assert set(new[1]["result"]["tools"][0]) == set(old[1]["result"]["tools"][0])
    for row in new[5:8]:
        result = row["result"]
        assert result["structuredContent"] == json.loads(result["content"][0]["text"])
    print(json.dumps(dict(result="pass", observations=12, exact_matches=8,
        error_code_matches=3, sanitized_framework_exception=True, child_exit_codes=[0,0])))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        asyncio.run(serve(sys.argv[2]))
    else:
        asyncio.run(main())
