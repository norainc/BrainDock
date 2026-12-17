"""受控 Wiki 分层与确定性草稿组装；无模型、索引或发布副作用。"""
import hashlib
import json
import re

import yaml

from .errors import KCEError
from .knowledge import parse_note
from .validation import validate_agent_draft

HEADINGS = {"Quick Knowledge": "quick", "Detailed Wiki": "detail", "Evidence": "evidence", "Related": "related"}


def split_sections(body: str) -> dict:
    """只识别二级 ATX 标题；代码围栏内的标题不参与切片。"""
    sections, active, lines = {}, None, []
    fence, width = None, 0
    def finish():
        if active is not None:
            sections[active] = "".join(lines).strip("\n")
    for line in body.splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*?)(?:\n)?$", line)
        if fence is not None:
            if marker and marker[1][0] == fence and len(marker[1]) >= width and not marker[2].strip():
                fence = None
            lines.append(line)
            continue
        if marker:
            # Backtick fence 的 info string 不能含 backtick。
            if marker[1][0] != "`" or "`" not in marker[2]:
                fence, width = marker[1][0], len(marker[1])
            lines.append(line)
            continue
        heading = re.match(r"^ {0,3}(#{1,2})[ \t]+(.*?)[ \t]*(?:\n)?$", line)
        if heading:
            finish()
            title = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2])
            active = HEADINGS.get(title) if len(heading[1]) == 2 else None
            if active in sections:
                raise KCEError("INVALID_ARGUMENT", "Wiki 目标章节重复，禁止歧义读取")
            lines = []
        else:
            lines.append(line)
    if fence is not None:
        raise KCEError("INVALID_ARGUMENT", "Wiki 代码围栏未闭合")
    finish()
    return sections


def text(value):
    if not isinstance(value, str) or not value.strip() or "\r" in value:
        raise KCEError("INVALID_ARGUMENT", "草稿文字必须为非空 LF 字符串")
    try:
        if len(value.encode("utf-8")) > 1024 * 1024:
            raise KCEError("BUDGET_EXCEEDED", "草稿文字超过预算")
    except UnicodeError:
        raise KCEError("INVALID_ARGUMENT", "草稿文字必须为 UTF-8") from None
    return value.rstrip()


class WikiService:
    def __init__(self, adapter):
        self.adapter = adapter

    async def read(self, identifier, *, section="quick", revision=None, max_tokens=1500, record_event=True):
        if (not isinstance(section, str) or section not in {"quick", "detail", "evidence", "full"}
                or type(max_tokens) is not int or not 1 <= max_tokens <= 16000
                or (revision is not None and (type(revision) is not int or revision < 1))):
            raise KCEError("INVALID_ARGUMENT", "Wiki 章节、版本或预算无效")
        if section == "quick":
            snapshot, projection = await self.adapter.read_with_projection(identifier, record_event=record_event)
        else:
            snapshot = await self.adapter.read(identifier, record_event=record_event)
            projection = None
        if revision is not None and snapshot["revision"] != revision:
            raise KCEError("CONFLICT", "Wiki 预期版本与当前批准不同")
        return self._project(snapshot, section=section, max_tokens=max_tokens,
                             _projection=(snapshot, snapshot["content"], projection))

    def _project(self, snapshot, *, section="quick", max_tokens=1500, _parsed=None, _projection=None):
        """仅供受信内部对本次Adapter完整读取结果投影；不是模型读入口。"""
        if (section not in {"quick", "detail", "evidence", "full"}
                or type(max_tokens) is not int or not 1 <= max_tokens <= 16000):
            raise KCEError("INVALID_ARGUMENT", "Wiki 章节或预算无效")
        if _parsed is None:
            metadata, body = parse_note(snapshot["content"])
        else:
            original, content, metadata, body = _parsed
            if original is not snapshot or content != snapshot["content"]:
                raise KCEError("STALE_INDEX", "章节解析与当前读取快照不一致")
        projection = None
        if _projection is not None:
            original, content, projection = _projection
            if original is not snapshot or content != snapshot["content"]:
                raise KCEError("STALE_INDEX", "派生章节与当前读取快照不一致")
        if section == "quick" and projection is not None and projection["quick"]:
            sections = {"quick": projection["quick"]}
        else:
            sections = split_sections(body)
        actual, reason = section, None
        if section != "full" and not sections.get(section, "").strip():
            actual, reason = "full", "section_missing"
        content = body if actual == "full" else sections[actual]
        units = len(content.encode("utf-8"))
        if units > max_tokens:
            raise KCEError("BUDGET_EXCEEDED", "Wiki 内容超过保守预算，未截断或替换证据")
        self.adapter.revalidate(snapshot)
        return {key: snapshot[key] for key in ("id", "revision", "checksum", "access_epoch", "sources")} | dict(
            requested_section=section, section=actual, fallback_reason=reason, content=content,
            section_checksum=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            status=metadata["status"], confidence=metadata["confidence"], tokens_estimate=units,
            budget_method="utf8_bytes_upper_bound", budget_scope="content", truncated=False)

    async def _sources(self, source_refs):
        if not isinstance(source_refs, list) or not 1 <= len(source_refs) <= 32:
            raise KCEError("INVALID_ARGUMENT", "来源必须为 1–32 个已审版本")
        seen = set()
        for reference in source_refs:
            if (not isinstance(reference, dict) or set(reference) != {"id", "revision", "checksum"}
                    or not isinstance(reference["id"], str) or not reference["id"].strip()
                    or reference["id"] in seen or type(reference["revision"]) is not int or reference["revision"] < 1
                    or not isinstance(reference["checksum"], str) or not re.fullmatch(r"[0-9a-f]{64}", reference["checksum"])):
                raise KCEError("INVALID_ARGUMENT", "来源版本契约无效或重复")
            seen.add(reference["id"])
        snapshots = []
        for reference in source_refs:
            snapshot = await self.adapter.read(reference["id"])
            if snapshot["revision"] != reference["revision"] or snapshot["checksum"] != reference["checksum"]:
                raise KCEError("CONFLICT", "来源版本或 checksum 已变化")
            snapshots.append(snapshot)
        for snapshot in snapshots:
            self.adapter.revalidate(snapshot)
        return snapshots

    async def _draft(self, relative, metadata, body, source_refs):
        # 先复制调用者的数据；await 期间外部变化不得改变已验证契约。
        try:
            metadata = json.loads(json.dumps(metadata, ensure_ascii=True))
            source_refs = json.loads(json.dumps(source_refs, ensure_ascii=True))
        except (TypeError, ValueError, RecursionError):
            raise KCEError("INVALID_ARGUMENT", "草稿输入无效") from None
        if not isinstance(metadata, dict) or metadata.get("related"):
            raise KCEError("INVALID_ARGUMENT", "草稿元数据无效，来源关系由服务生成")
        snapshots = await self._sources(source_refs)
        metadata["sources"] = [reference["id"] for reference in source_refs]
        metadata["related"] = [dict(type="derived_from", target=ref["id"], revision=str(ref["revision"])) for ref in source_refs]
        canonical = validate_agent_draft(metadata)
        levels = {"public": 0, "private": 1, "confidential": 2}
        for snapshot in snapshots:
            source, _ = parse_note(snapshot["content"])
            if ((source["scope"] != "public" and metadata.get("scope") != source["scope"])
                    or levels.get(metadata.get("sensitivity"), -1) < levels[source["sensitivity"]]):
                raise KCEError("FORBIDDEN", "草稿不得改变受限来源归属或降低敏感级别")
        evidence = "\n".join(json.dumps(ref, ensure_ascii=True, sort_keys=True) for ref in source_refs)
        body = text(body) + "\n\n## Evidence\n```json\n" + evidence + "\n```"
        split_sections(body)
        # 固定 BM 规范格式在 frontmatter 后保留空行，提交前确定该字节。
        content = "---\n" + yaml.safe_dump(canonical | {"embed": False}, allow_unicode=True) + "---\n\n" + body
        for snapshot in snapshots:
            self.adapter.revalidate(snapshot)
        result = await self.adapter.create_draft(relative, content)
        # 写入可能已完成；若来源变更，只报失败并保留未审草稿，禁止自动重试或删除。
        for snapshot in snapshots:
            self.adapter.revalidate(snapshot)
        return result | dict(source_refs=source_refs)

    async def capture(self, relative, metadata, *, content, source_refs):
        return await self._draft(relative, metadata, "# Captured Material\n" + text(content), source_refs)

    async def distill(self, relative, metadata, *, quick, detail, source_refs):
        body = "## Quick Knowledge\n" + text(quick) + "\n\n## Detailed Wiki\n" + text(detail)
        return await self._draft(relative, metadata, body, source_refs)
