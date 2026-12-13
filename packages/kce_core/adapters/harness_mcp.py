"""MCP SDK 2.3.0 stdio 适配；只用白名单工具，不暴露资源、提示或任意后端。"""
import json
import logging
from importlib.metadata import version

from ..errors import KCEError


def make_server(gateway):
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
                if name == "kb_capture" else "Read untrusted domain data or capability recommendations. No execution."),
                input_schema=schema, annotations=ToolAnnotations(readOnlyHint=name != "kb_capture",
                    destructiveHint=False, idempotentHint=name in {"kb_read", "kb_search", "cap_discover"}, openWorldHint=False))
                for name, schema in tools.items()]

        async def call_tool(self, name, arguments, context=None):
            result = await gateway.call(name, arguments)
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
                structured_content=result, is_error=not result["ok"])

    # 不将第三方库调试日志或协议输入写入普通日志。
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    return GatewayServer("KCE controlled synthetic gateway")


def make_stdio_server(gateway):
    from mcp.server.lowlevel import Server
    from mcp import types
    from mcp.shared.exceptions import MCPError
    from mcp.server.subscriptions import InMemorySubscriptionBus, ListenHandler

    service = make_server(gateway)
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


async def run_stdio(gateway):
    from mcp.server.stdio import stdio_server

    server = make_stdio_server(gateway)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())
