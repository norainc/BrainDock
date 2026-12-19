"""MCP SDK 2.3.0 stdio 适配；只用白名单工具，不暴露资源、提示或任意后端。"""
import asyncio
from contextlib import suppress
from dataclasses import replace
import json
import logging
from importlib.metadata import version
from threading import RLock

from ..errors import KCEError


class BoundedCommitStream:
    """将知识响应提交接入单槽有界输出流；入队前在协调锁内复核戳记。"""

    def __init__(self, downstream, gateway, *, maxsize=1):
        self.downstream = downstream
        self.gateway = gateway
        self.lock = RLock()
        self.queue = asyncio.Queue(maxsize=maxsize)
        self.credentials = {}

    def register(self, request_id, stamp):
        with self.lock:
            self.credentials[request_id] = stamp

    async def pump(self):
        while True:
            message = await self.queue.get()
            await self.downstream.send(message)

    def _reject_message(self, message, response, result, request_id, code):
        rejected = dict(
            request_id=request_id,
            ok=False,
            error=dict(code=code, message="提交前知识状态或输出通道不可用，未返回正文"),
            untrusted_data=True,
        )
        updated_result = dict(result)
        updated_result.update(
            structuredContent=rejected,
            content=[dict(type="text", text=json.dumps(rejected, ensure_ascii=False))],
            isError=True,
        )
        updated_response = response.model_copy(update=dict(result=updated_result))
        if hasattr(message.message, "root"):
            updated_envelope = message.message.model_copy(update=dict(root=updated_response))
            return replace(message, message=updated_envelope)
        return replace(message, message=updated_response)

    async def send(self, message):
        response = getattr(message.message, "root", message.message)
        result = getattr(response, "result", None)
        payload = result.get("structuredContent") if isinstance(result, dict) else None
        request_id = payload.get("request_id") if isinstance(payload, dict) else None
        if isinstance(payload, dict) and payload.get("ok") is True and request_id in self.credentials:
            with self.lock:
                expected_stamp = self.credentials.pop(request_id, None)
            stamp_fn, lock_ctx_fn = self.gateway.commit_guard()
            stale = expected_stamp is None
            full = False
            with self.lock:
                try:
                    with lock_ctx_fn():
                        try:
                            current_stamp = stamp_fn()
                        except Exception:
                            stale = True
                        else:
                            stale = stale or (current_stamp != expected_stamp)
                        full = self.queue.full()
                        if not stale and not full:
                            self.queue.put_nowait(message)
                            return
                except Exception:
                    stale = True
            rejected_msg = self._reject_message(
                message, response, result, request_id, "CONFLICT" if stale else "UNAVAILABLE"
            )
            await self.queue.put(rejected_msg)
            return
        await self.queue.put(message)

    async def aclose(self):
        if hasattr(self.downstream, "aclose"):
            await self.downstream.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.aclose()


def make_server(gateway, *, on_knowledge_success=None):
    if version("mcp") != "2.3.0":
        raise KCEError("UNSUPPORTED", "仅认证固定 MCP SDK 2.3.0")
    from mcp.server import MCPServer
    from mcp.types import Tool, ToolAnnotations, CallToolResult, TextContent

    class GatewayServer(MCPServer):
        async def list_tools(self):
            try:
                tools = gateway.tools()
            except Exception:
                return []  # 策略不可用时不缓存/暴露旧工具；调用仍再次鉴权。
            return [Tool(name=name, description=(
                "Create an unreviewed draft only. Never publishes. Do not retry unknown writes."
                if name == "kb_capture"
                else "Append one short L1 clue line to inbox/notes only. Never writes formal rules or secrets."
                if name == "kb_clue"
                else "Read untrusted domain data or capability recommendations. No execution."),
                input_schema=schema, annotations=ToolAnnotations(readOnlyHint=name not in {"kb_capture", "kb_clue"},
                    destructiveHint=False, idempotentHint=name in {"kb_read", "kb_search", "cap_discover"}, openWorldHint=False))
                for name, schema in tools.items()]

        async def call_tool(self, name, arguments, context=None):
            stamp = None
            if on_knowledge_success is not None and name in ("kb_search", "kb_read"):
                try:
                    stamp_fn, lock_ctx_fn = gateway.commit_guard()
                    with lock_ctx_fn():
                        stamp = stamp_fn()
                except Exception:
                    stamp = None
            result = await gateway.call(name, arguments)
            if (on_knowledge_success is not None and name in ("kb_search", "kb_read")
                    and isinstance(result, dict) and result.get("ok") and isinstance(result.get("request_id"), str)):
                on_knowledge_success(result["request_id"], stamp)
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
                structured_content=result, is_error=not result["ok"])

    # 不将第三方库调试日志或协议输入写入普通日志。
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    return GatewayServer("KCE controlled synthetic gateway")


def make_stdio_server(gateway, *, on_knowledge_success=None):
    from mcp.server.lowlevel import Server
    from mcp import types
    from mcp.shared.exceptions import MCPError
    from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler

    service = make_server(gateway, on_knowledge_success=on_knowledge_success)
    server = Server(service.name, on_subscriptions_listen=ListenHandler(InMemorySubscriptionBus()))

    async def list_tools(context, params):
        return types.ListToolsResult(tools=await service.list_tools())

    async def call_tool(context, params):
        try:
            return await service.call_tool(params.name, params.arguments or {})
        except MCPError:
            raise
        except Exception:
            return types.CallToolResult(content=[types.TextContent(type="text", text="KCE tool unavailable")],
                                        is_error=True)

    async def list_resources(context, params):
        return types.ListResourcesResult(resources=await service.list_resources())

    async def list_templates(context, params):
        return types.ListResourceTemplatesResult(resource_templates=await service.list_resource_templates())

    async def list_prompts(context, params):
        return types.ListPromptsResult(prompts=await service.list_prompts())

    async def read_resource(context, params):
        raise MCPError(code=types.INVALID_PARAMS, message="Resource unavailable", data={"uri": str(params.uri)})

    async def get_prompt(context, params):
        raise ValueError("Prompt unavailable")

    for method, model, handler in (
        ("tools/list", types.PaginatedRequestParams, list_tools),
        ("tools/call", types.CallToolRequestParams, call_tool),
        ("resources/list", types.PaginatedRequestParams, list_resources),
        ("resources/templates/list", types.PaginatedRequestParams, list_templates),
        ("resources/read", types.ReadResourceRequestParams, read_resource),
        ("prompts/list", types.PaginatedRequestParams, list_prompts),
        ("prompts/get", types.GetPromptRequestParams, get_prompt),
    ):
        server.add_request_handler(method, model, handler)
    return server


async def run_stdio_streams(gateway, read, write):
    stream = BoundedCommitStream(write, gateway)
    server = make_stdio_server(gateway, on_knowledge_success=stream.register)
    pump_task = asyncio.create_task(stream.pump())
    try:
        await server.run(read, stream, server.create_initialization_options())
    finally:
        with stream.lock:
            stream.credentials.clear()
        pump_task.cancel()
        with suppress(asyncio.CancelledError):
            await pump_task


async def run_stdio(gateway):
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read, write):
        await run_stdio_streams(gateway, read, write)
