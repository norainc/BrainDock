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
