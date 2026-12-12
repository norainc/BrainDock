"""BM 1.0.0 公开 MCP 映射；不暴露任意工具、项目或覆盖选项。"""
import asyncio
import json
from .search import search_paths, validate_query

from ..errors import KCEError


class BasicMemoryMCP:
    def __init__(self, session, *, project: str, timeout: float = 10):
        if not isinstance(project, str) or not project.strip() or timeout <= 0:
            raise KCEError("INVALID_ARGUMENT", "BM 受信连接配置无效")
        self._session, self._project, self._timeout = session, project, timeout

    async def _call(self, tool, arguments):
        try:
            result = await asyncio.wait_for(
                self._session.call_tool(tool, arguments | {"project": self._project, "output_format": "json"}),
                self._timeout)
            if result.is_error:
                raise KCEError("UNAVAILABLE", "BM 拒绝请求；未确认操作完成")
            payload = result.structured_content
            if not isinstance(payload, dict):
                payload = json.loads("".join(block.text for block in result.content if block.type == "text"))
            if not isinstance(payload, dict):
                raise ValueError("object required")
            return payload
        except KCEError:
            raise
        except Exception:
            raise KCEError("UNAVAILABLE", "BM 连接或响应不可用；不自动重试写入") from None

    async def read(self, relative: str) -> dict:
        payload = await self._call("bm_read", {"identifier": relative, "include_frontmatter": True, "include_content": True})
        if not isinstance(payload.get("content"), str) or not isinstance(payload.get("checksum"), str):
            raise KCEError("UNAVAILABLE", "BM 正文响应不完整")
        # 不透传第三方元数据、资源或指令；知识层还须比较实际正文。
        return {"content": payload["content"], "checksum": payload["checksum"]}

    async def ready(self):
        """只读固定项目的一页元数据；不枚举其他项目或向模型返回结果。"""
        payload = await self._call("bm_project", dict(command="recent", since="1d", items=["note"], page=1, page_size=1))
        if set(payload) == {"result"}:
            payload = payload["result"]
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except (ValueError, TypeError):
                raise KCEError("UNAVAILABLE", "BM 项目未通过只读就绪检查") from None
        if (not isinstance(payload, dict) or set(payload) != {"results", "page", "page_size", "has_more"}
                or not isinstance(payload["results"], list) or len(payload["results"]) > 1
                or any(not isinstance(row, dict) for row in payload["results"])
                or type(payload["page"]) is not int or payload["page"] != 1
                or type(payload["page_size"]) is not int or payload["page_size"] != 1
                or type(payload["has_more"]) is not bool):
            raise KCEError("UNAVAILABLE", "BM 项目未通过只读就绪检查")

    async def create(self, relative: str, content: str) -> None:
        await self._call("bm_write", {"identifier": relative, "content": content, "overwrite": False})

    async def search(self, query: str) -> dict:
        validate_query(query)
        payload = await self._call("bm_search", dict(query=query, mode="text", items=["note"],
            compact=True, page=1, page_size=30))
        # FastMCP 4.1.3 对 str|dict 返回使用 result 包装；仅此固定已验形状。
        if set(payload) == {"result"}:
            payload = payload["result"]
        return search_paths(payload)
