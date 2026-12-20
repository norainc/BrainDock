"""可选语义向量检索插件槽位（KCE-P08 / ADR-059）：默认关闭、核心零依赖、仅索引已批准快照。

设计边界：
- 纯 Python 标准库实现（SQLite WAL + float32 BLOB + 余弦相似度），不引入第三方向量库或常驻服务；
- 通过 EmbeddingProvider 协议解耦本地/外部模型；is_cloud=True 在未显式授权（allow_cloud=True）时一律 FORBIDDEN；
- 仅索引已批准且非外部参考剪藏（kind == "knowledge"）的正文快照，绑定 domain_id / access_epoch / commit_stamp；
- 任何提供商故障、维度异常、NaN/Inf、坏库或过期索引均安全降级回纯 FTS5，且绝不绕过诚实拒答或逐条授权复核。
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re
import sqlite3
import struct
from typing import Protocol, Sequence, runtime_checkable
import unicodedata

from ._compat import is_junction
from .derived_fts import CJK_RE, LATIN_RE, NOTE_LIMIT, _doc_kind, _stamp_digest, _tags_text
from .errors import KCEError
from .knowledge import parse_note, read_note_bytes, safe_note_path

SEMANTIC_APP_ID = 0x4B434556  # "KCEV"
SEMANTIC_SCHEMA_VERSION = 1
MAX_DIMENSION = 4096
MAX_EMBED_TEXT_CHARS = 8192
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")


@runtime_checkable
class EmbeddingProvider(Protocol):
    """可插拔语义向量提供商协议（本地模型或经授权的外部适配器）。"""

    provider_id: str
    model_id: str
    dimension: int
    is_cloud: bool

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """将文本列表编码为固定维度浮点向量列表。"""
        ...


class LocalCharNgramEmbeddingProvider:
    """纯标准库确定性本地字符 n-gram 哈希向量提供商（零网络、零外部依赖）。"""

    is_cloud: bool = False

    def __init__(self, *, dimension: int = 128, model_id: str = "char-ngram-hash-v1"):
        if type(dimension) is not int or not 16 <= dimension <= MAX_DIMENSION:
            raise KCEError("INVALID_ARGUMENT", f"向量维度须在 16 至 {MAX_DIMENSION} 之间")
        self.provider_id = "local_char_ngram"
        self.model_id = model_id
        self.dimension = dimension

    def _features(self, text: str) -> list[str]:
        norm = unicodedata.normalize("NFKC", text or "").casefold()
        feats: list[str] = []
        for run in CJK_RE.findall(norm):
            for ch in run:
                feats.append("c1:" + ch)
            for i in range(len(run) - 1):
                feats.append("c2:" + run[i : i + 2])
            for i in range(len(run) - 2):
                feats.append("c3:" + run[i : i + 3])
        for word in LATIN_RE.findall(norm):
            if len(word) >= 2:
                feats.append("w:" + word)
                padded = f"<{word}>"
                for i in range(len(padded) - 2):
                    feats.append("l3:" + padded[i : i + 3])
        return feats

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        dim = self.dimension
        for text in texts:
            vec = [0.0] * dim
            feats = self._features(text)
            if not feats:
                vec[0] = 1.0
            else:
                for feat in feats:
                    digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                    val = int.from_bytes(digest[:4], "little")
                    sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                    vec[val % dim] += sign
            out.append(vec)
        return out


def _validate_provider(provider: EmbeddingProvider, *, allow_cloud: bool) -> None:
    if not isinstance(provider, EmbeddingProvider):
        raise KCEError("INVALID_ARGUMENT", "语义向量提供商未实现 EmbeddingProvider 协议")
    if not isinstance(provider.provider_id, str) or not _ID_RE.fullmatch(provider.provider_id):
        raise KCEError("INVALID_ARGUMENT", "语义向量 provider_id 无效")
    if not isinstance(provider.model_id, str) or not _ID_RE.fullmatch(provider.model_id):
        raise KCEError("INVALID_ARGUMENT", "语义向量 model_id 无效")
    if type(provider.dimension) is not int or not 1 <= provider.dimension <= MAX_DIMENSION:
        raise KCEError("INVALID_ARGUMENT", f"语义向量维度须在 1 至 {MAX_DIMENSION} 之间")
    if type(provider.is_cloud) is not bool:
        raise KCEError("INVALID_ARGUMENT", "语义向量 is_cloud 必须为布尔值")
    if provider.is_cloud and not allow_cloud:
        raise KCEError("FORBIDDEN", "当前域策略禁止云端语义向量模型（需显式 allow_cloud=True）")


def _normalize_vector(raw_vec: Sequence[float], expected_dim: int) -> list[float]:
    if not isinstance(raw_vec, (list, tuple)) or len(raw_vec) != expected_dim:
        raise KCEError("UNAVAILABLE", f"语义向量维度不匹配（期望 {expected_dim}）")
    floats: list[float] = []
    norm_sq = 0.0
    for val in raw_vec:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise KCEError("UNAVAILABLE", "语义向量包含非数值元素")
        fval = float(val)
        if not math.isfinite(fval):
            raise KCEError("UNAVAILABLE", "语义向量包含 NaN 或 Inf")
        floats.append(fval)
        norm_sq += fval * fval
    norm = math.sqrt(norm_sq)
    if norm <= 1e-12:
        raise KCEError("UNAVAILABLE", "语义向量为零向量，无法归一化")
    return [v / norm for v in floats]


def _pack_unit_vec(unit_vec: list[float]) -> bytes:
    return struct.pack(f"<{len(unit_vec)}f", *unit_vec)


def _unpack_unit_vec(blob: bytes, expected_dim: int) -> tuple[float, ...]:
    expected_bytes = expected_dim * 4
    if not isinstance(blob, (bytes, bytearray)) or len(blob) != expected_bytes:
        raise KCEError("UNAVAILABLE", "派生语义索引向量长度损坏")
    return struct.unpack(f"<{expected_dim}f", blob)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class SemanticVectorIndex:
    """单域派生 SQLite 语义向量索引（仅索引已批准知识快照，可删可重建）。"""

    def __init__(
        self,
        db_path: Path,
        domain_id: str,
        provider: EmbeddingProvider,
        *,
        allow_cloud: bool = False,
        auto_sync: bool = True,
    ):
        if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
            raise KCEError("INVALID_ARGUMENT", "派生语义索引域标识无效")
        _validate_provider(provider, allow_cloud=allow_cloud)
        raw_path = Path(db_path)
        for part in (raw_path, *raw_path.parents):
            if part.is_symlink() or is_junction(part):
                raise KCEError("FORBIDDEN", "派生语义索引路径不允许符号链接")
        self.db_path = raw_path.absolute()
        self.domain_id = domain_id
        self.provider = provider
        self.allow_cloud = bool(allow_cloud)
        self.auto_sync = bool(auto_sync)

    def _validate_path(self, *, must_exist: bool) -> None:
        if self.db_path.is_symlink() or is_junction(self.db_path) or (self.db_path.exists() and self.db_path.is_dir()):
            raise KCEError("FORBIDDEN", "派生语义索引路径为符号链接或目录")
        if must_exist and not self.db_path.is_file():
            raise KCEError("UNAVAILABLE", "派生语义索引尚未初始化")

    def _open(self, *, create: bool) -> sqlite3.Connection:
        self._validate_path(must_exist=not create)
        if create:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = None
        try:
            con = sqlite3.connect(str(self.db_path), timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            if con is not None:
                con.close()
            raise KCEError("UNAVAILABLE", "派生语义索引无法打开或已损坏") from None

        try:
            app_id = con.execute("PRAGMA application_id").fetchone()[0]
            user_ver = con.execute("PRAGMA user_version").fetchone()[0]
            has_meta = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone() is not None

            if not has_meta:
                if not create:
                    raise KCEError("UNAVAILABLE", "派生语义索引结构缺失")
                con.executescript(
                    f"""
                    PRAGMA application_id = {SEMANTIC_APP_ID};
                    PRAGMA user_version = {SEMANTIC_SCHEMA_VERSION};
                    CREATE TABLE meta (
                        k TEXT PRIMARY KEY,
                        v TEXT NOT NULL
                    );
                    CREATE TABLE semantic_docs (
                        id TEXT PRIMARY KEY,
                        relative TEXT NOT NULL UNIQUE,
                        revision INTEGER NOT NULL,
                        checksum TEXT NOT NULL,
                        vec BLOB NOT NULL
                    );
                    """
                )
                con.executemany(
                    "INSERT INTO meta (k, v) VALUES (?, ?)",
                    [
                        ("domain_id", self.domain_id),
                        ("provider_id", self.provider.provider_id),
                        ("model_id", self.provider.model_id),
                        ("dimension", str(self.provider.dimension)),
                        ("access_epoch", "0"),
                        ("commit_stamp_sha256", ""),
                    ],
                )
                con.commit()
            else:
                if app_id != SEMANTIC_APP_ID or user_ver != SEMANTIC_SCHEMA_VERSION:
                    raise KCEError("UNAVAILABLE", "派生语义索引签名或版本不匹配")
                meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
                if meta.get("domain_id") != self.domain_id:
                    raise KCEError("FORBIDDEN", "派生语义索引属于其他域")
                if not create and (
                    meta.get("provider_id") != self.provider.provider_id
                    or meta.get("model_id") != self.provider.model_id
                    or meta.get("dimension") != str(self.provider.dimension)
                ):
                    raise KCEError("STALE_INDEX", "派生语义索引与当前模型/维度配置不一致，需重建")
        except KCEError:
            con.close()
            raise
        except sqlite3.Error:
            con.close()
            raise KCEError("UNAVAILABLE", "派生语义索引完整性校验失败") from None
        return con

    def sync(self, authority) -> dict:
        """从 PublicationAuthority 已批准快照增量同步语义向量（绝不索引草稿、撤权项或参考剪藏）。"""
        if authority.domain_id != self.domain_id:
            raise KCEError("FORBIDDEN", "派生语义索引与发布权威域不匹配")
        state = authority._state()
        stamp_sha = _stamp_digest(authority.commit_stamp())
        access_epoch = int(state.get("access_epoch", 0))
        records = state.get("records", {})
        root = authority.root

        con = self._open(create=True)
        try:
            meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            model_changed = (
                meta.get("provider_id") != self.provider.provider_id
                or meta.get("model_id") != self.provider.model_id
                or meta.get("dimension") != str(self.provider.dimension)
            )
            existing: dict[str, tuple[str, int, str]] = {}
            if not model_changed:
                for doc_id, rel, rev, csum in con.execute(
                    "SELECT id, relative, revision, checksum FROM semantic_docs"
                ).fetchall():
                    existing[doc_id] = (rel, int(rev), csum)

            active_ids: set[str] = set()
            to_embed: list[tuple[str, str, int, str, str]] = []  # (id, rel, rev, csum, text)

            for asset_id, rec in records.items():
                if not isinstance(rec, dict) or rec.get("state") != "active":
                    continue
                try:
                    grant = authority.lookup(asset_id)
                except KCEError as err:
                    if err.code == "UNAVAILABLE":
                        raise
                    continue
                doc_id = grant.id
                rel = grant.relative
                rev = int(grant.revision)
                csum = grant.sha256
                try:
                    path = safe_note_path(root, rel)
                    raw = read_note_bytes(path, NOTE_LIMIT)
                    if hashlib.sha256(raw).hexdigest() != csum:
                        continue
                    metadata, body = parse_note(raw.decode("utf-8"))
                except (KCEError, UnicodeDecodeError, OSError):
                    continue
                if _doc_kind(metadata, rel) != "knowledge":
                    continue
                active_ids.add(doc_id)
                if existing.get(doc_id) == (rel, rev, csum):
                    continue
                title = str(metadata.get("title") or "")
                tags = _tags_text(metadata)
                combined = f"{title}\n{tags}\n{body}"[:MAX_EMBED_TEXT_CHARS]
                to_embed.append((doc_id, rel, rev, csum, combined))

            embedded_blobs: list[tuple[str, str, int, str, bytes]] = []
            if to_embed:
                try:
                    vectors = self.provider.embed_texts([item[4] for item in to_embed])
                except KCEError:
                    raise
                except Exception as exc:
                    raise KCEError("UNAVAILABLE", f"语义向量模型调用失败: {type(exc).__name__}") from None
                if not isinstance(vectors, list) or len(vectors) != len(to_embed):
                    raise KCEError("UNAVAILABLE", "语义向量返回数量与输入不一致")
                for (doc_id, rel, rev, csum, _), raw_vec in zip(to_embed, vectors):
                    unit = _normalize_vector(raw_vec, self.provider.dimension)
                    embedded_blobs.append((doc_id, rel, rev, csum, _pack_unit_vec(unit)))

            with con:
                if model_changed:
                    con.execute("DELETE FROM semantic_docs")
                else:
                    stale_ids = [doc_id for doc_id in existing if doc_id not in active_ids]
                    if stale_ids:
                        con.executemany("DELETE FROM semantic_docs WHERE id = ?", [(d,) for d in stale_ids])
                if embedded_blobs:
                    con.executemany(
                        "INSERT OR REPLACE INTO semantic_docs (id, relative, revision, checksum, vec) VALUES (?, ?, ?, ?, ?)",
                        embedded_blobs,
                    )
                con.executemany(
                    "INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)",
                    [
                        ("domain_id", self.domain_id),
                        ("provider_id", self.provider.provider_id),
                        ("model_id", self.provider.model_id),
                        ("dimension", str(self.provider.dimension)),
                        ("access_epoch", str(access_epoch)),
                        ("commit_stamp_sha256", stamp_sha),
                    ],
                )

            return dict(
                domain_id=self.domain_id,
                provider_id=self.provider.provider_id,
                model_id=self.provider.model_id,
                dimension=self.provider.dimension,
                indexed_notes=len(active_ids),
                newly_embedded=len(embedded_blobs),
                access_epoch=access_epoch,
                commit_stamp_sha256=stamp_sha,
            )
        finally:
            con.close()

    def search(
        self,
        query: str,
        *,
        authority=None,
        limit: int = 10,
        min_score: float = 0.25,
    ) -> dict:
        """在已批准语义向量快照上计算余弦相似度，不修改任何源文件。"""
        if not isinstance(query, str) or not query.strip() or len(query) > 1024:
            raise KCEError("INVALID_ARGUMENT", "语义检索查询无效")
        if type(limit) is not int or not 1 <= limit <= 30:
            raise KCEError("INVALID_ARGUMENT", "语义检索 limit 无效")

        if authority is not None:
            if authority.domain_id != self.domain_id:
                raise KCEError("FORBIDDEN", "派生语义索引与发布权威域不匹配")
            expected_stamp = _stamp_digest(authority.commit_stamp())
            needs_sync = not self.db_path.is_file()
            if not needs_sync:
                con = self._open(create=False)
                try:
                    meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
                    needs_sync = meta.get("commit_stamp_sha256") != expected_stamp
                finally:
                    con.close()
            if needs_sync:
                if self.auto_sync:
                    self.sync(authority)
                else:
                    raise KCEError("STALE_INDEX", "派生语义索引已过期")

        try:
            q_vecs = self.provider.embed_texts([query])
        except KCEError:
            raise
        except Exception as exc:
            raise KCEError("UNAVAILABLE", f"语义向量查询编码失败: {type(exc).__name__}") from None
        if not isinstance(q_vecs, list) or len(q_vecs) != 1:
            raise KCEError("UNAVAILABLE", "语义向量查询编码返回数量异常")
        q_unit = _normalize_vector(q_vecs[0], self.provider.dimension)

        con = self._open(create=False)
        try:
            rows = con.execute("SELECT relative, vec FROM semantic_docs").fetchall()
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "派生语义索引读取失败") from None
        finally:
            con.close()

        scored: list[tuple[float, str]] = []
        for rel, blob in rows:
            doc_unit = _unpack_unit_vec(blob, self.provider.dimension)
            sim = _dot(q_unit, doc_unit)
            if sim >= min_score:
                scored.append((round(min(max(sim, 0.0), 1.0), 6), rel))
        scored.sort(key=lambda item: (-item[0], item[1]))
        has_more = len(scored) > limit
        top = scored[:limit]
        return dict(
            paths=[rel for _, rel in top],
            scores={rel: score for score, rel in top},
            has_more=has_more,
            provider_id=self.provider.provider_id,
            model_id=self.provider.model_id,
        )


def inspect_semantic_readonly(db_path: Path, domain_id: str, expected_stamp: str) -> dict:
    """只读检查可选语义向量索引状态（供 workspace_status 使用）。"""
    if not db_path.is_file() or db_path.is_symlink() or is_junction(db_path):
        return dict(enabled=False, exists=False, indexed_notes=0, synced=False, provider_id=None, model_id=None)
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            app_id = con.execute("PRAGMA application_id").fetchone()[0]
            if app_id != SEMANTIC_APP_ID:
                return dict(enabled=True, exists=True, indexed_notes=0, synced=False, provider_id=None, model_id=None)
            meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            count = int(con.execute("SELECT COUNT(*) FROM semantic_docs").fetchone()[0])
            synced = (
                meta.get("domain_id") == domain_id
                and meta.get("commit_stamp_sha256") == expected_stamp
            )
            return dict(
                enabled=True,
                exists=True,
                indexed_notes=count,
                synced=synced,
                provider_id=meta.get("provider_id"),
                model_id=meta.get("model_id"),
            )
        finally:
            con.close()
    except sqlite3.Error:
        return dict(enabled=True, exists=True, indexed_notes=0, synced=False, provider_id=None, model_id=None)
