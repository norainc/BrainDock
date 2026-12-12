"""Synthetic wire-shape PoC, NOT a production Composer or security boundary."""
import sys
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("KCE G0 synthetic tools")
names = [f"dummy_{i:02d}" for i in range(12)]
annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                              openWorldHint=False) if "--read-only" in sys.argv else None
if "--proxy" in sys.argv:
    @server.tool(annotations=annotations)
    def discover(query: str) -> list[str]:
        """Discover a synthetic tool by exact name."""
        return [query] if query in names else []

    @server.tool(annotations=annotations)
    def describe(name: str) -> dict:
        """Read a synthetic tool's schema."""
        if name not in names:
            raise ValueError("Not allowlisted")
        return {"name": name, "inputSchema": {"type": "object", "properties": {"value": {"type": "integer"}}, "required": ["value"], "additionalProperties": False}}

    @server.tool(annotations=annotations)
    def execute(name: str, value: int) -> int:
        """Execute an allowlisted synthetic integer operation, with no side effects."""
        if name not in names:
            raise ValueError("Not allowlisted")
        return value + 1
else:
    for name in names:
        def operation(value: int) -> int:
            """Increment one synthetic integer. No file, network, shell, or database access."""
            return value + 1
        server.tool(name=name, annotations=annotations)(operation)

if __name__ == "__main__":
    server.run()
