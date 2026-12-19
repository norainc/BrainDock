"""单域派生 SQLite FTS5 索引（ADR-058 / KCE-P01）：仅索引已批准快照，可删可重建。

特性（纯 Python 标准库，零新增第三方依赖，不修改 Basic Memory 内部 DB）：
- 中英双语预切分：NFKC 归一化、CJK bigram 切分与拉丁词项提取；
- 噪声抑制：借助 fts5vocab 计算双字 wordness = df(xy) / min(df(x), df(y)) >= 0.12；
- 字段加权 BM25：title=4.0、tags=3.0、body=1.0；
- 本地确定性诚实拒答：库外生字（alien_chars）、库外核心实词（outside_words）、外部参考剪藏分离；
- 安全边界：绑定 domain_id / access_epoch / commit_stamp，撤权或控制面变化即时失效，坏库/缺库 fail-closed。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

from .errors import KCEError
from .knowledge import parse_note, read_note_bytes, safe_note_path

APP_ID = 0x4B434546  # "KCEF"
SCHEMA_VERSION = 2
WORDNESS_MIN = 0.12
BM25_FLOOR = 1.2
NOTE_LIMIT = 1024 * 1024
HUB_DEGREE = 12
EDGE_WEIGHTS = {"supersedes": 1.0, "link": 0.6, "cocite": 0.6}

WIKILINK_RE = re.compile(r"\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
MDLINK_RE = re.compile(r"\]\(<?([^)<>]+?\.md)>?(?:#[^)]*)?\)")

CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")
LATIN_RE = re.compile(r"[a-z0-9_]+")

QUERY_STOP = frozenset({
    "什么", "怎么", "怎样", "能不", "不能", "是不", "不是", "哪个", "哪些", "哪里", "应该",
    "可以", "现在", "到底", "一下", "我的", "我们", "你的", "为什", "么要", "有没", "没有",
    "是什", "么样", "要不", "不要", "还是", "这个", "那个", "如何", "多少", "关于", "帮我",
    "请问", "一个", "一下",
})

EN_FUNCTION = frozenset(
    "a an the and or but if then so of to in on at by for from with about into over under as is are was were be been "
    "being am do does did done doing have has had having can could should would will shall may might must need needs "
    "what which who whom whose when where why how many much long often far old there here this that these those it its "
    "i me my we us our you your he him his she her they them their one ones any some all each every no not more most "
    "less other else than too very just also only ever still again use used using get got make made way ways thing "
    "things please tell know want like".split()
)

FUNCTION_CHARS = frozenset("的了我你他她吗呢吧啊么什是在有和与及就也都还被把给让从到对向为以")


def is_cjk_bigram(token: str) -> bool:
    return len(token) == 2 and bool(CJK_RE.fullmatch(token))


def tokenize_text(text: str) -> list[str]:
    """将文本切分为 CJK bigram（单字保留）与长度 >=2 的拉丁词项。"""
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    out: list[str] = []
    for run in CJK_RE.findall(normalized):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    out.extend(word for word in LATIN_RE.findall(normalized) if len(word) >= 2)
    return out


def cjk_unigrams(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    return sorted({ch for run in CJK_RE.findall(normalized) for ch in run})


def query_tokens(query: str) -> list[str]:
    """提取去重查询词项；移除中英文停用功能词（若全为功能词则回退原词）。"""
    raw: list[str] = []
    for token in tokenize_text(query):
        if len(token) == 1 and CJK_RE.fullmatch(token):
            continue
        if token not in QUERY_STOP and token not in raw:
            raw.append(token)
    filtered = [token for token in raw if token not in EN_FUNCTION]
    if filtered:
        return filtered
    if raw:
        return raw
    # 单汉字短查询（如 "撤"）兜底
    return cjk_unigrams(query)


def _stamp_digest(stamp) -> str:
    payload = json.dumps(list(stamp), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _doc_kind(metadata: dict, relative: str) -> str:
    note_type = str(metadata.get("type") or "").strip().lower()
    if note_type == "source" or relative.startswith("sources/"):
        return "reference"
    return "knowledge"


def _tags_text(metadata: dict) -> str:
    parts: list[str] = []
    for field in ("tags", "topics", "aliases"):
        value = metadata.get(field)
        if isinstance(value, list):
            parts.extend(str(item) for item in value if item)
        elif isinstance(value, str) and value.strip():
            parts.append(value.strip())
    return " ".join(parts)


def _norm_link_key(ref: str) -> str:
    cleaned = unicodedata.normalize("NFKC", (ref or "")).strip().strip("/").replace("\\", "/").casefold()
    return cleaned[:-3] if cleaned.endswith(".md") else cleaned


def _name_keys(asset_id: str, relative: str) -> list[str]:
    full = _norm_link_key(relative)
    stem = full.rsplit("/", 1)[-1]
    return list(dict.fromkeys([asset_id.casefold(), full, stem]))


def _extract_edges(asset_id: str, relative: str, metadata: dict, body: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for key in ("supersedes", "superseded_by", "replaces", "replaced_by"):
        val = metadata.get(key)
        vals = val if isinstance(val, list) else ([val] if isinstance(val, str) and val.strip() else [])
        for item in vals:
            links = WIKILINK_RE.findall(str(item)) + MDLINK_RE.findall(str(item))
            targets = links if links else [str(item)]
            for target in targets:
                norm = _norm_link_key(target)
                if norm:
                    out.append(("supersedes", norm))
    sup_keys = {k for _, k in out}
    for target in WIKILINK_RE.findall(body) + MDLINK_RE.findall(body):
        norm = _norm_link_key(target)
        if norm and norm not in sup_keys:
            out.append(("link", norm))
    self_keys = set(_name_keys(asset_id, relative))
    return [edge for edge in dict.fromkeys(out) if edge[1] and edge[1] not in self_keys]


class DerivedFTSIndex:
    """单域派生 SQLite FTS5 索引；只读已批准快照，不修改权威源或 BM 数据库。"""

    def __init__(self, db_path: Path, domain_id: str, *, auto_sync: bool = True):
        if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
            raise KCEError("INVALID_ARGUMENT", "派生索引域标识无效")
        self.db_path = Path(db_path).absolute()
        self.domain_id = domain_id
        self.auto_sync = bool(auto_sync)

    def _validate_path(self, *, must_exist: bool) -> None:
        if self.db_path.is_symlink() or (self.db_path.exists() and self.db_path.is_dir()):
            raise KCEError("FORBIDDEN", "派生索引路径为符号链接或目录")
        if must_exist and not self.db_path.is_file():
            raise KCEError("UNAVAILABLE", "派生 FTS5 索引尚未初始化")

    def _open(self, *, create: bool) -> sqlite3.Connection:
        self._validate_path(must_exist=not create)
        if create:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            con = sqlite3.connect(str(self.db_path), timeout=30)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "派生 FTS5 索引无法打开或已损坏") from None

        try:
            app_id = con.execute("PRAGMA application_id").fetchone()[0]
            user_ver = con.execute("PRAGMA user_version").fetchone()[0]
            has_meta = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            if not has_meta:
                if not create:
                    con.close()
                    raise KCEError("UNAVAILABLE", "派生 FTS5 索引缺少元数据表")
                self._init_schema(con)
                return con
            if app_id != APP_ID or user_ver != SCHEMA_VERSION:
                if create:
                    self._init_schema(con)
                    return con
                con.close()
                raise KCEError("UNAVAILABLE", "派生 FTS5 索引格式或版本不匹配")
            row = con.execute("SELECT v FROM meta WHERE k='domain_id'").fetchone()
            if not row:
                con.close()
                raise KCEError("UNAVAILABLE", "派生 FTS5 索引缺少域绑定")
            if row[0] != self.domain_id:
                con.close()
                raise KCEError("FORBIDDEN", "派生 FTS5 索引不属于当前域")
            return con
        except KCEError:
            raise
        except sqlite3.Error:
            con.close()
            raise KCEError("UNAVAILABLE", "派生 FTS5 索引损坏") from None

    def _init_schema(self, con: sqlite3.Connection) -> None:
        con.executescript(
            f"""
            PRAGMA application_id = {APP_ID};
            PRAGMA user_version = {SCHEMA_VERSION};
            DROP TABLE IF EXISTS vrow;
            DROP TABLE IF EXISTS docs;
            DROP TABLE IF EXISTS indexed_docs;
            DROP TABLE IF EXISTS edges;
            DROP TABLE IF EXISTS names;
            DROP TABLE IF EXISTS cocite;
            DROP TABLE IF EXISTS meta;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE indexed_docs(
                asset_id TEXT PRIMARY KEY,
                rel TEXT NOT NULL,
                revision INTEGER NOT NULL,
                checksum TEXT NOT NULL,
                kind TEXT NOT NULL,
                rid INTEGER NOT NULL
            );
            CREATE TABLE edges(
                src_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                target_key TEXT NOT NULL
            );
            CREATE INDEX idx_edges_src ON edges(src_id);
            CREATE INDEX idx_edges_target ON edges(kind, target_key);
            CREATE TABLE names(
                asset_id TEXT NOT NULL,
                key TEXT NOT NULL
            );
            CREATE INDEX idx_names_key ON names(key);
            CREATE TABLE cocite(
                a_id TEXT NOT NULL,
                b_id TEXT NOT NULL,
                weight REAL NOT NULL,
                PRIMARY KEY(a_id, b_id)
            );
            CREATE VIRTUAL TABLE docs USING fts5(
                asset_id UNINDEXED,
                rel UNINDEXED,
                title,
                tags,
                body,
                uni,
                kind UNINDEXED,
                confidence UNINDEXED,
                revision UNINDEXED,
                checksum UNINDEXED,
                tokenize='unicode61'
            );
            CREATE VIRTUAL TABLE vrow USING fts5vocab(docs, 'row');
            """
        )
        con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('domain_id', ?)", (self.domain_id,))
        con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('access_epoch', '0')")
        con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('commit_stamp_sha256', '')")
        con.commit()

    def _meta(self, con: sqlite3.Connection) -> dict[str, str]:
        return {k: v for k, v in con.execute("SELECT k, v FROM meta").fetchall()}

    def sync(self, authority) -> dict:
        """从 PublicationAuthority 同步当前有效已批准快照，绝不索引草稿、撤回或篡改文件。"""
        if getattr(authority, "domain_id", None) != self.domain_id:
            raise KCEError("FORBIDDEN", "批准权威不属于当前派生索引域")
        try:
            stamp = authority.commit_stamp()
            state = authority._state()
        except KCEError:
            raise
        except Exception:
            raise KCEError("UNAVAILABLE", "无法读取批准权威状态以同步派生索引") from None

        stamp_sha = _stamp_digest(stamp)
        epoch = int(state.get("access_epoch", 0))
        active_records = {
            asset_id: record
            for asset_id, record in state.get("records", {}).items()
            if record.get("state") == "active"
        }

        con = self._open(create=True)
        try:
            existing = {
                row[0]: (row[1], row[2], row[3], row[4], row[5])
                for row in con.execute("SELECT asset_id, rel, revision, checksum, kind, rid FROM indexed_docs")
            }
            added = updated = removed = skipped = 0

            # 1. 移除已撤回、删除或失效的旧记录
            valid_grants = {}
            for asset_id in active_records:
                try:
                    grant = authority.lookup(asset_id)
                    valid_grants[asset_id] = grant
                except KCEError as err:
                    if err.code == "UNAVAILABLE":
                        raise
                    skipped += 1

            for asset_id, (_, _, _, _, rid) in list(existing.items()):
                if asset_id not in valid_grants:
                    con.execute("DELETE FROM docs WHERE rowid=?", (rid,))
                    con.execute("DELETE FROM indexed_docs WHERE asset_id=?", (asset_id,))
                    con.execute("DELETE FROM edges WHERE src_id=?", (asset_id,))
                    con.execute("DELETE FROM names WHERE asset_id=?", (asset_id,))
                    con.execute("DELETE FROM cocite WHERE a_id=? OR b_id=?", (asset_id, asset_id))
                    removed += 1

            # 2. 增量写入新增或版本/校验和变化的已批准文档
            for asset_id, grant in valid_grants.items():
                prev = existing.get(asset_id)
                if prev is not None and prev[0] == grant.relative and prev[1] == grant.revision and prev[2] == grant.sha256:
                    continue
                path = safe_note_path(authority.root, grant.relative)
                raw = read_note_bytes(path, NOTE_LIMIT)
                if hashlib.sha256(raw).hexdigest() != grant.sha256:
                    skipped += 1
                    continue
                metadata, body = parse_note(raw.decode("utf-8"))
                if metadata.get("id") != asset_id:
                    skipped += 1
                    continue
                kind = _doc_kind(metadata, grant.relative)
                title_raw = str(metadata.get("title") or "")
                tags_raw = _tags_text(metadata)
                title_toks = " ".join(tokenize_text(title_raw))
                tags_toks = " ".join(tokenize_text(tags_raw))
                body_toks = " ".join(tokenize_text(body))
                uni_toks = " ".join(cjk_unigrams(title_raw + " " + tags_raw + " " + body))
                confidence = str(metadata.get("confidence") or "unverified")

                if prev is not None:
                    con.execute("DELETE FROM docs WHERE rowid=?", (prev[4],))
                    con.execute("DELETE FROM indexed_docs WHERE asset_id=?", (asset_id,))
                    con.execute("DELETE FROM edges WHERE src_id=?", (asset_id,))
                    con.execute("DELETE FROM names WHERE asset_id=?", (asset_id,))
                    updated += 1
                else:
                    added += 1

                cur = con.execute(
                    "INSERT INTO docs(asset_id, rel, title, tags, body, uni, kind, confidence, revision, checksum) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (asset_id, grant.relative, title_toks, tags_toks, body_toks, uni_toks,
                     kind, confidence, str(grant.revision), grant.sha256),
                )
                con.execute(
                    "INSERT INTO indexed_docs(asset_id, rel, revision, checksum, kind, rid) VALUES(?, ?, ?, ?, ?, ?)",
                    (asset_id, grant.relative, grant.revision, grant.sha256, kind, cur.lastrowid),
                )
                con.executemany(
                    "INSERT INTO names(asset_id, key) VALUES(?, ?)",
                    [(asset_id, key) for key in _name_keys(asset_id, grant.relative)],
                )
                con.executemany(
                    "INSERT INTO edges(src_id, kind, target_key) VALUES(?, ?, ?)",
                    [(asset_id, ekind, ekey) for ekind, ekey in _extract_edges(asset_id, grant.relative, metadata, body)],
                )

            con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('access_epoch', ?)", (str(epoch),))
            con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('commit_stamp_sha256', ?)", (stamp_sha,))
            con.commit()
            total = con.execute("SELECT COUNT(*) FROM indexed_docs").fetchone()[0]
            return dict(
                domain_id=self.domain_id,
                access_epoch=epoch,
                commit_stamp_sha256=stamp_sha,
                total=total,
                added=added,
                updated=updated,
                removed=removed,
                skipped=skipped,
            )
        except KCEError:
            raise
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "同步派生 FTS5 索引时发生数据库错误") from None
        finally:
            con.close()

    def _term_df(self, con: sqlite3.Connection, terms_list: list[str]) -> dict[str, int]:
        unique = sorted(set(t for t in terms_list if t))
        if not unique:
            return {}
        marks = ",".join("?" * len(unique))
        rows = con.execute(f"SELECT term, doc FROM vrow WHERE term IN ({marks})", unique).fetchall()
        return {term: int(doc) for term, doc in rows}

    def _title_or_tag_terms(self, con: sqlite3.Connection, bigrams: list[str]) -> set[str]:
        found: set[str] = set()
        for bg in bigrams:
            escaped = bg.replace('"', "")
            if not escaped:
                continue
            hit = con.execute(
                "SELECT 1 FROM docs WHERE docs MATCH ? LIMIT 1",
                (f'{{title tags}} : "{escaped}"',),
            ).fetchone()
            if hit:
                found.add(bg)
        return found

    def search(self, query: str, *, authority=None, limit: int = 30, include_references: bool = True) -> dict:
        """执行派生 FTS5 检索与本地确定性诚实拒答判断。"""
        if not isinstance(query, str) or not query.strip() or len(query) > 1024:
            raise KCEError("INVALID_ARGUMENT", "派生索引查询无效")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise KCEError("INVALID_ARGUMENT", "派生索引候选上限无效")

        if authority is not None:
            if getattr(authority, "domain_id", None) != self.domain_id:
                raise KCEError("FORBIDDEN", "批准权威与派生索引域不一致")
            current_stamp_sha = _stamp_digest(authority.commit_stamp())
            if not self.db_path.is_file():
                if self.auto_sync:
                    self.sync(authority)
                else:
                    raise KCEError("UNAVAILABLE", "派生 FTS5 索引尚未构建")
            else:
                con_check = self._open(create=False)
                try:
                    stored_sha = self._meta(con_check).get("commit_stamp_sha256", "")
                finally:
                    con_check.close()
                if stored_sha != current_stamp_sha:
                    if self.auto_sync:
                        self.sync(authority)
                    else:
                        raise KCEError("STALE_INDEX", "派生 FTS5 索引已落后于最新批准状态")

        con = self._open(create=False)
        try:
            n_docs = con.execute("SELECT COUNT(*) FROM indexed_docs").fetchone()[0]
            if n_docs == 0:
                return dict(paths=[], scores={}, kinds={}, has_more=False, refused=True,
                            refusal_reason="empty_index", reference_only=False, signals={})

            raw_tokens = query_tokens(query)
            if not raw_tokens:
                return dict(paths=[], scores={}, kinds={}, has_more=False, refused=True,
                            refusal_reason="no_terms", reference_only=False, signals={})

            q_unigrams = [ch for ch in cjk_unigrams(query) if ch not in FUNCTION_CHARS]
            df = self._term_df(con, raw_tokens + q_unigrams)

            # 诚实拒答信号 1：整库从未出现过的非虚词汉字（alien_chars）
            alien_chars = [ch for ch in q_unigrams if df.get(ch, 0) == 0]
            # 诚实拒答信号 2：整库从未出现过的拉丁实词（len >= 3）
            latin_terms = [t for t in raw_tokens if not is_cjk_bigram(t) and not CJK_RE.fullmatch(t)]
            absent_latin = [t for t in latin_terms if len(t) >= 3 and df.get(t, 0) == 0]

            present = [t for t in raw_tokens if df.get(t, 0) > 0]
            if not present:
                reason = "alien_chars" if alien_chars else "outside_words"
                return dict(
                    paths=[], scores={}, kinds={}, has_more=False, refused=True,
                    refusal_reason=reason, reference_only=False,
                    signals=dict(alien_chars=len(alien_chars), absent_latin=len(absent_latin),
                                 present_terms=0, query_terms=len(raw_tokens)),
                )

            # 双字 wordness 消噪：过滤跨词边界的伪 bigram，保留标题/标签中实际出现的词
            present_bigrams = [t for t in present if is_cjk_bigram(t)]
            named_bigrams = self._title_or_tag_terms(con, present_bigrams)
            effective_tokens: list[str] = []
            for tok in present:
                if not is_cjk_bigram(tok) or tok in named_bigrams:
                    effective_tokens.append(tok)
                else:
                    denom = min(df.get(tok[0], 0), df.get(tok[1], 0))
                    wordness = (df.get(tok, 0) / denom) if denom > 0 else 0.0
                    if wordness >= WORDNESS_MIN:
                        effective_tokens.append(tok)
            if not effective_tokens:
                effective_tokens = present

            match_expr = "{title tags body} : (" + " OR ".join(
                '"' + t.replace('"', "") + '"' for t in effective_tokens
            ) + ")"
            rows = con.execute(
                "SELECT asset_id, rel, kind, title, tags, body, "
                "bm25(docs, 0.0, 0.0, 4.0, 3.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0) AS score "
                "FROM docs WHERE docs MATCH ? ORDER BY score LIMIT ?",
                (match_expr, limit + 1),
            ).fetchall()

            has_more = len(rows) > limit
            rows = rows[:limit]
            if not rows:
                return dict(paths=[], scores={}, kinds={}, has_more=False, refused=True,
                            refusal_reason="no_match", reference_only=False, signals={})

            # 分离知识页与外部参考剪藏页
            knowledge_rows = [r for r in rows if r[2] != "reference"]
            reference_rows = [r for r in rows if r[2] == "reference"]
            reference_only = (len(knowledge_rows) == 0 and len(reference_rows) > 0)
            active_rows = rows if include_references else knowledge_rows
            if not active_rows:
                return dict(paths=[], scores={}, kinds={}, has_more=False, refused=True,
                            refusal_reason="reference_only", reference_only=True, signals={})

            # 诚实拒答评估（基于首条候选的真实词项命中数与库外信号；优先报告具体库外信号）
            top_row = active_rows[0]
            top_pos_bm25 = max(0.0, -float(top_row[6]))
            top_tokens = set((top_row[3] + " " + top_row[4] + " " + top_row[5]).split())
            matched_on_top = sum(1 for t in effective_tokens if t in top_tokens)
            scale = min(1.0, max(0.15, n_docs / 1000.0))

            refused = False
            refusal_reason = None
            if alien_chars and matched_on_top < 2:
                refused, refusal_reason = True, "alien_chars"
            elif absent_latin and (matched_on_top <= 2 or len(absent_latin) >= matched_on_top):
                refused, refusal_reason = True, "outside_words"
            elif n_docs > 3 and top_pos_bm25 < BM25_FLOOR * scale and matched_on_top < len(raw_tokens):
                refused, refusal_reason = True, "low_bm25"

            signals = dict(
                alien_chars=len(alien_chars),
                absent_latin=len(absent_latin),
                present_terms=len(present),
                effective_terms=len(effective_tokens),
                matched_on_top=matched_on_top,
                top_bm25=round(top_pos_bm25, 4),
            )
            if refused:
                return dict(paths=[], scores={}, kinds={}, has_more=False, refused=True,
                            refusal_reason=refusal_reason, reference_only=reference_only, signals=signals)

            # 组装归一化分数（0..1，平滑单调；极小库 N<=3 时 BM25 IDF 趋近 0，以词项覆盖保底）
            paths: list[str] = []
            scores: dict[str, float] = {}
            kinds: dict[str, str] = {}
            for asset_id, rel, kind, t_tok, tg_tok, b_tok, raw_bm25 in active_rows:
                if rel in scores:
                    continue
                pos = max(0.0, -float(raw_bm25))
                norm = pos / (pos + 8.0) if pos > 0 else 0.0
                if norm < 0.01:
                    doc_toks = set((t_tok + " " + tg_tok + " " + b_tok).split())
                    cov = sum(1 for t in effective_tokens if t in doc_toks) / max(1, len(effective_tokens))
                    norm = max(norm, 0.5 * cov)
                # 外部参考资料不压过同分自有规则页
                if kind == "reference":
                    norm *= 0.85
                paths.append(rel)
                scores[rel] = round(norm, 6)
                kinds[rel] = kind

            return dict(
                paths=paths,
                scores=scores,
                kinds=kinds,
                associated=self._associated_in_con(con, [r[0] for r in active_rows[:3]], exclude={r[0] for r in active_rows[:3]}, limit=2),
                has_more=has_more,
                refused=False,
                refusal_reason=None,
                reference_only=reference_only,
                signals=signals,
            )
        except KCEError:
            raise
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "派生 FTS5 索引查询失败") from None
        finally:
            con.close()

    def record_cocite(self, asset_ids: list[str], *, weight: float = 1.0) -> int:
        """基于脱敏共现资产 ID 记录轻量共现边（绝不记录查询原文）。"""
        ids = sorted({str(aid).strip() for aid in asset_ids if isinstance(aid, str) and aid.strip()})
        if len(ids) < 2 or weight <= 0:
            return 0
        con = self._open(create=False)
        try:
            valid = {
                row[0]
                for row in con.execute(
                    f"SELECT asset_id FROM indexed_docs WHERE asset_id IN ({','.join('?' * len(ids))})",
                    ids,
                ).fetchall()
            }
            valid_sorted = sorted(valid)
            pairs = [(a, b) for i, a in enumerate(valid_sorted) for b in valid_sorted[i + 1 :]]
            for a_id, b_id in pairs:
                con.execute(
                    "INSERT INTO cocite(a_id, b_id, weight) VALUES(?, ?, ?) "
                    "ON CONFLICT(a_id, b_id) DO UPDATE SET weight = weight + excluded.weight",
                    (a_id, b_id, float(weight)),
                )
            con.commit()
            return len(pairs)
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "写入共现边失败") from None
        finally:
            con.close()

    def _associated_in_con(
        self,
        con: sqlite3.Connection,
        seed_ids: list[str],
        *,
        exclude: set[str],
        limit: int = 2,
    ) -> list[dict]:
        """从直接命中种子出发沿 link/supersedes/cocite 做一跳联想扩散；自动剔除枢纽页与未批准页。"""
        if not seed_ids or limit <= 0:
            return []
        marks = ",".join("?" * len(seed_ids))
        # 1) 双向解析 link / supersedes 边
        raw_edges = con.execute(
            f"SELECT e.src_id, n.asset_id, e.kind FROM edges e JOIN names n ON n.key = e.target_key "
            f"WHERE e.src_id IN ({marks})",
            seed_ids,
        ).fetchall()
        raw_edges += con.execute(
            f"SELECT n.asset_id, e.src_id, e.kind FROM names n JOIN edges e ON e.target_key = n.key "
            f"WHERE n.asset_id IN ({marks})",
            seed_ids,
        ).fetchall()
        # 2) 共现边
        cocite_rows = con.execute(
            f"SELECT a_id, b_id, weight FROM cocite WHERE a_id IN ({marks}) OR b_id IN ({marks})",
            seed_ids + seed_ids,
        ).fetchall()

        scores: dict[str, float] = {}
        via: dict[str, set[str]] = {}
        seed_set = set(seed_ids)
        for src, dst, kind in raw_edges:
            if dst in exclude or dst == src:
                continue
            w = EDGE_WEIGHTS.get(kind, 0.0)
            if w > 0:
                scores[dst] = scores.get(dst, 0.0) + w
                via.setdefault(dst, set()).add(kind)
        for a_id, b_id, weight in cocite_rows:
            dst = b_id if a_id in seed_set else a_id
            if dst in exclude or dst in seed_set:
                continue
            sat = min(1.0, float(weight) / 5.0)
            scores[dst] = scores.get(dst, 0.0) + EDGE_WEIGHTS["cocite"] * sat
            via.setdefault(dst, set()).add("cocite")

        if not scores:
            return []

        cand_ids = list(scores)
        cmarks = ",".join("?" * len(cand_ids))
        # 仅保留当前仍在 indexed_docs 中的已批准非参考页
        approved = {
            row[0]: (row[1], row[2])
            for row in con.execute(
                f"SELECT asset_id, rel, kind FROM indexed_docs WHERE asset_id IN ({cmarks})",
                cand_ids,
            ).fetchall()
            if row[2] != "reference"
        }
        if not approved:
            return []

        # 过滤枢纽页（出度 + 入度 >= HUB_DEGREE）
        out_deg = dict(
            con.execute(
                f"SELECT src_id, COUNT(*) FROM edges WHERE src_id IN ({cmarks}) GROUP BY src_id",
                cand_ids,
            ).fetchall()
        )
        in_deg = dict(
            con.execute(
                f"SELECT n.asset_id, COUNT(*) FROM names n JOIN edges e ON e.target_key = n.key "
                f"WHERE n.asset_id IN ({cmarks}) GROUP BY n.asset_id",
                cand_ids,
            ).fetchall()
        )

        ranked: list[dict] = []
        for aid, sc in scores.items():
            if aid not in approved:
                continue
            if (out_deg.get(aid, 0) + in_deg.get(aid, 0)) >= HUB_DEGREE:
                continue
            rel, kind = approved[aid]
            ranked.append(dict(id=aid, relative=rel, kind=kind, assoc_score=round(sc, 4), via=sorted(via.get(aid, set()))))
        ranked.sort(key=lambda item: (-item["assoc_score"], item["id"]))
        return ranked[:limit]

    def associated_for(self, seed_ids: list[str], *, authority=None, limit: int = 2) -> list[dict]:
        """公开一跳联想查询入口；若传入 authority 且状态变化则同步或拒绝。"""
        if authority is not None:
            if getattr(authority, "domain_id", None) != self.domain_id:
                raise KCEError("FORBIDDEN", "批准权威与派生索引域不一致")
            current_sha = _stamp_digest(authority.commit_stamp())
            if not self.db_path.is_file():
                if self.auto_sync:
                    self.sync(authority)
                else:
                    raise KCEError("UNAVAILABLE", "派生 FTS5 索引尚未构建")
            else:
                con_c = self._open(create=False)
                try:
                    stored = self._meta(con_c).get("commit_stamp_sha256", "")
                finally:
                    con_c.close()
                if stored != current_sha:
                    if self.auto_sync:
                        self.sync(authority)
                    else:
                        raise KCEError("STALE_INDEX", "派生 FTS5 索引已落后于最新批准状态")
        con = self._open(create=False)
        try:
            return self._associated_in_con(con, list(seed_ids), exclude=set(seed_ids), limit=limit)
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "联想边查询失败") from None
        finally:
            con.close()
