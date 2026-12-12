"""本地schema探测专用100个纯只读合成工具；无文件/网络/执行能力。"""
import asyncio
import json
from mcp.server import MCPServer
from mcp.types import Tool, ToolAnnotations, CallToolResult, TextContent


class SyntheticTools(MCPServer):
    async def list_tools(self):
        return [Tool(name=f"synthetic_{index:03d}", description=f"Read synthetic constant {index}. "
            "This local synthetic test tool has no file, network, process or credential access.",
            input_schema=dict(type="object", properties={}, additionalProperties=False),
            annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
            for index in range(100)]

    async def call_tool(self, name, arguments, context=None):
        allowed = name in {f"synthetic_{index:03d}" for index in range(100)} and arguments == {}
        payload = dict(ok=allowed, marker=name if allowed else "UNSUPPORTED")
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload))],
            structured_content=payload, is_error=not allowed)


if __name__ == "__main__":
    asyncio.run(SyntheticTools("KCE014 schema-only synthetic fixture").run_stdio_async())
