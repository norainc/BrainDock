"""受信批准快照与 BM 实际输出的一致性检查；不是发布/身份认证服务。"""
import asyncio
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re

import yaml

from .deployment import resolve_within
from .errors import KCEError
from .validation import parse_yaml, validate_agent_draft, validate_knowledge
from ._compat import is_junction


@dataclass(frozen=True)
class WikiProjectionRef:
    candidate_id: str
    sha256: str
    sources: tuple[tuple[str, str, int | None, str | None], ...]


@dataclass(frozen=True)
class ReadGrant:
    domain_id: str
    id: str
    relative: str
    revision: int
    sha256: str
    access_epoch: int
    reviewer_id: str
    wiki_projection: WikiProjectionRef | None = None


def safe_note_path(root: Path, relative: str) -> Path:
    """只准明确 Markdown 路径；任何链接组件均拒绝，不把它当 OS 防护。"""
    path = resolve_within(root, relative)
    lexical = root / relative.replace("\\", "/")
    if path.suffix.lower() != ".md":
        raise KCEError("FORBIDDEN", "只允许知识 Markdown 路径")
    for component in (lexical, *lexical.parents):
        if component == root:
            break
        if component.is_symlink() or is_junction(component):
            raise KCEError("FORBIDDEN", "知识路径不允许链接")
    return path


def note_paths(root: Path):
    """无持久索引；创建前校验域内 ID，拒绝被链接隐藏的知识目录。"""
    try:
        def refuse_scan(error):
            raise error
        for directory, directories, files in os.walk(root, followlinks=False, onerror=refuse_scan):
            directories[:] = [name for name in directories if name not in {".git", ".obsidian", ".knowledge"}]
            for name in directories:
                child = Path(directory) / name
                if child.is_symlink() or is_junction(child):
                    raise KCEError("FORBIDDEN", "知识目录不允许链接")
            for name in files:
                if name.lower().endswith(".md"):
                    relative = (Path(directory) / name).relative_to(root).as_posix()
                    yield safe_note_path(root, relative)
    except OSError:
        raise KCEError("UNAVAILABLE", "无法检查知识目录") from None


def parse_note(content: str) -> tuple[dict, str]:
    if not isinstance(content, str) or "\r" in content:
        raise KCEError("INVALID_ARGUMENT", "知识必须为 UTF-8/LF Markdown")
    lines = content.splitlines(keepends=True)
    if not lines or lines[0] != "---\n":
        raise KCEError("INVALID_ARGUMENT", "缺少知识 frontmatter")
    end = next((index for index in range(1, len(lines)) if lines[index].rstrip("\n") == "---"), None)
    if end is None:
        raise KCEError("INVALID_ARGUMENT", "知识 frontmatter 未闭合")
    return parse_yaml("".join(lines[1:end])), "".join(lines[end + 1:])


def read_note_bytes(path: Path, limit: int) -> bytes:
    try:
        with path.open("rb") as file:
            raw = file.read(limit + 1)
        if len(raw) > limit:
            raise KCEError("BUDGET_EXCEEDED", "知识超过本地读取预算")
        raw.decode("utf-8")
        return raw
    except (OSError, UnicodeError):
        raise KCEError("UNAVAILABLE", "知识文件不可读") from None


class KnowledgeAdapter:
    def __init__(self, root: Path, domain_id: str, backend, grant_lookup, *,
                 materialization_timeout: float = 5, max_note_bytes: int = 1024 * 1024,
                 event_collector=None, projection_reader=None):
        self.root = Path(root).resolve()
        if not self.root.is_dir() or not domain_id or materialization_timeout <= 0 or max_note_bytes <= 0:
            raise KCEError("INVALID_ARGUMENT", "知识 Adapter 受信配置无效")
        self.domain_id, self.backend, self.grant_lookup = domain_id, backend, grant_lookup
        self.timeout, self.limit = materialization_timeout, max_note_bytes
        self._create_lock = asyncio.Lock()
        self.event_collector = event_collector
        self._projection_reader = projection_reader

    def _grant(self, identifier: str) -> ReadGrant:
        try:
            grant = self.grant_lookup(identifier)
        except Exception:
            raise KCEError("UNAVAILABLE", "批准状态不可用") from None
        if (not isinstance(grant, ReadGrant) or grant.domain_id != self.domain_id or grant.id != identifier
                or type(grant.revision) is not int or grant.revision < 1
                or type(grant.access_epoch) is not int or grant.access_epoch < 0
                or not isinstance(grant.reviewer_id, str) or not grant.reviewer_id.strip()
                or not isinstance(grant.sha256, str) or not re.fullmatch("[0-9a-f]{64}", grant.sha256)):
            raise KCEError("FORBIDDEN", "知识未获有效批准")
        return grant

    def _authority(self, grant: ReadGrant, *, parsed=None) -> tuple[bytes, dict]:
        path = safe_note_path(self.root, grant.relative)
        if not path.is_file():
            raise KCEError("FORBIDDEN", "知识未获有效批准")
        raw = read_note_bytes(path, self.limit)
        if hashlib.sha256(raw).hexdigest() != grant.sha256:
            raise KCEError("STALE_INDEX", "批准的知识字节已变更")
        if parsed is not None and raw == parsed[0]:
            metadata = parsed[1]
        else:
            metadata, _ = parse_note(raw.decode("utf-8"))
        canonical = validate_knowledge(metadata)
        if (canonical["id"] != grant.id or canonical["revision"] != grant.revision
                or canonical["status"] not in {"reviewed", "verified"} or not canonical["sources"]
                or path.relative_to(self.root).parts[0].casefold() in {"inbox", "archive"}):
            raise KCEError("FORBIDDEN", "批准版本与知识状态不一致")
        return raw, metadata

    async def _matching_backend(self, relative: str, authority: bytes):
        try:
            result = await self.backend.read(relative)
            if (not isinstance(result, dict) or not isinstance(result.get("content"), str)
                    or len(result["content"]) > self.limit
                    or result["content"].encode("utf-8") != authority
                    or result.get("checksum") != hashlib.sha256(authority).hexdigest()):
                raise KCEError("STALE_INDEX", "BM 实际内容与权威文件不一致")
        except KCEError:
            raise
        except Exception:
            raise KCEError("UNAVAILABLE", "BM 读取不可用") from None

    async def read(self, identifier: str, *, record_event=True) -> dict:
        snapshot, _ = await self._read_snapshot(identifier, record_event=record_event, with_projection=False)
        return snapshot

    async def read_with_projection(self, identifier: str, *, record_event=True):
        """内部读取。配置投影读取器仅打开派生文件，沿用相同完整批准流程。"""
        return await self._read_snapshot(identifier, record_event=record_event, with_projection=True)

    async def _read_snapshot(self, identifier, *, record_event, with_projection):
        grant = self._grant(identifier)
        parsed = self._authority(grant)
        authority, metadata = parsed
        await self._matching_backend(grant.relative, authority)
        current = self._grant(identifier)
        if current != grant or self._authority(current, parsed=parsed)[0] != authority:
            raise KCEError("STALE_INDEX", "读取期间批准版本发生变化")
        projection = None
        if with_projection and self._projection_reader is not None and grant.wiki_projection is not None:
            projection = self._projection_reader(grant)
        if record_event and self.event_collector is not None:
            # 仅在授权与实际内容复查成功后记录最小事件；观测失败不能放宽授权。
            try:
                self.event_collector.record_read(grant.id, grant.revision, domain_id=self.domain_id)
            except Exception:
                pass
        final = self._grant(identifier)
        if final != grant or self._authority(final, parsed=parsed)[0] != authority:
            raise KCEError("STALE_INDEX", "输出前批准版本发生变化")
        snapshot = {"id": grant.id, "revision": grant.revision, "checksum": grant.sha256,
                    "access_epoch": grant.access_epoch, "sources": metadata["sources"], "content": authority.decode("utf-8")}
        return snapshot, projection

    def revalidate(self, snapshot: dict) -> None:
        """受信派生出口在返回或写入前复核已有完整读取快照。"""
        grant = self._grant(snapshot["id"])
        if (grant.revision != snapshot["revision"] or grant.sha256 != snapshot["checksum"]
                or grant.access_epoch != snapshot["access_epoch"]
                or self._authority(grant)[0].decode("utf-8") != snapshot["content"]):
            raise KCEError("STALE_INDEX", "派生输出前批准版本发生变化")

    async def create_draft(self, relative: str, content: str) -> dict:
        async with self._create_lock:
            path = safe_note_path(self.root, relative)
            normalized = path.relative_to(self.root).as_posix()
            if normalized.split("/")[0] != "inbox":
                raise KCEError("FORBIDDEN", "只能创建 inbox 草稿")
            if not isinstance(content, str):
                raise KCEError("INVALID_ARGUMENT", "草稿必须为 UTF-8 字符串")
            try:
                content_bytes = content.encode("utf-8")
            except UnicodeError:
                raise KCEError("INVALID_ARGUMENT", "草稿必须为 UTF-8 字符串") from None
            if len(content_bytes) > self.limit:
                raise KCEError("BUDGET_EXCEEDED", "草稿超过本地写入预算")
            metadata, body = parse_note(content)
            # BM 1.0.0 markdown_processor 使用 rstrip；先明确规范化候选，
            # 再严格比较落盘正文。正式版本的字节比较绝不做此转换。
            normalized_body = body.rstrip()
            normalized_body_changed = normalized_body != body
            body = normalized_body
            canonical = validate_agent_draft(metadata)
            if canonical["revision"] != 1 or "permalink" in metadata or metadata.get("embed", False) is not False:
                raise KCEError("INVALID_ARGUMENT", "新草稿只准初始版本，禁止自定 BM 地址或嵌入")
            if path.exists():
                raise KCEError("CONFLICT", "草稿路径已存在")
            if not path.parent.is_dir():
                raise KCEError("INVALID_ARGUMENT", "草稿父目录必须预先准备")
            ids = set()
            for existing in note_paths(self.root):
                parsed, _ = parse_note(read_note_bytes(existing, self.limit).decode("utf-8"))
                identifier = validate_knowledge(parsed)["id"]
                if identifier in ids or identifier == canonical["id"]:
                    raise KCEError("CONFLICT", "知识 ID 已存在或重复")
                ids.add(identifier)
            prepared = "---\n" + yaml.safe_dump(canonical | {"embed": False}, allow_unicode=True) + "---\n" + body
            try:
                await self.backend.create(normalized, prepared)
            except KCEError:
                raise
            except Exception:
                raise KCEError("UNAVAILABLE", "草稿接受状态未知；不得自动重试") from None
            deadline = asyncio.get_running_loop().time() + self.timeout
            while not path.is_file():
                if asyncio.get_running_loop().time() >= deadline:
                    raise KCEError("UNAVAILABLE", "草稿已接受但未确认落盘；不得自动重试")
                await asyncio.sleep(min(0.05, self.timeout))
            safe_note_path(self.root, normalized)
            authority = read_note_bytes(path, self.limit)
            persisted, persisted_body = parse_note(authority.decode("utf-8"))
            if (validate_agent_draft(persisted) != canonical or persisted_body != body
                    or persisted.get("embed") is not False):
                raise KCEError("STALE_INDEX", "已落盘草稿与提交内容不一致")
            await self._matching_backend(normalized, authority)
            if safe_note_path(self.root, normalized) != path or read_note_bytes(path, self.limit) != authority:
                raise KCEError("STALE_INDEX", "草稿验证期间文件变更")
            return {"id": canonical["id"], "revision": 1, "state": "persisted", "status": "draft",
                    "normalized": normalized_body_changed,
                    "checksum": hashlib.sha256(authority).hexdigest()}
