"""固定 BM 搜索响应只留下候选路径；正文及分数一律不透传。"""
from ..errors import KCEError


def validate_query(query):
    if not isinstance(query, str) or not query.strip() or len(query) > 1024:
        raise KCEError("INVALID_ARGUMENT", "BM 查询无效")


def search_paths(payload):
    if (not isinstance(payload, dict) or not isinstance(payload.get("results"), list)
            or len(payload["results"]) > 30 or type(payload.get("has_more")) is not bool):
        raise KCEError("UNAVAILABLE", "BM 搜索响应不完整")
    paths = []
    for item in payload["results"]:
        if not isinstance(item, dict) or not isinstance(item.get("file_path"), str):
            raise KCEError("UNAVAILABLE", "BM 搜索候选无效")
        if item["file_path"] not in paths:
            paths.append(item["file_path"])
    return dict(paths=paths, has_more=payload["has_more"])
