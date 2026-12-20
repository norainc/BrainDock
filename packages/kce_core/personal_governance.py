"""个人分层写入治理（ADR-058 / KCE-P02）：L1 线索轻量写 + L2 极简批量审核。

边界约束：
- L1 线索严格限定于 inbox/notes/YYYY-MM-DD.md，拦截秘密形状与注入，绝不进入正式批准或派生 FTS5 索引；
- L2 正式规则与 Wiki 页坚持 draft-only + PublicationAuthority CAS 发布，通过批量审核降低个人确认成本。
"""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import hashlib
from pathlib import Path
import re
import sys

from .errors import KCEError
from .knowledge import parse_note, read_note_bytes, safe_note_path
from .validation import validate_agent_draft
from ._compat import is_junction

CLUE_KINDS = frozenset({"decision", "correction", "note"})
GOVERNANCE_MODES = frozenset({"strict", "draft_visible"})
CLUE_MAX_CHARS = 500
NOTE_LIMIT = 1024 * 1024

SECRET_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("api_sk_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("kv_secret", re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{8,}")),
)


def contains_secret_shape(text: str) -> str | None:
    """有限已知秘密形状扫描；命中则返回规则名，否则返回 None。"""
    if not isinstance(text, str):
        return None
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return name
    return None


def _reject_symlink_chain(root: Path, relative_parts: tuple[str, ...]) -> Path:
    current = root.resolve()
    for part in relative_parts:
        current = current / part
        if current.is_symlink() or is_junction(current):
            raise KCEError("FORBIDDEN", "个人治理路径不允许符号链接")
    return current


def append_personal_clue(
    root: Path,
    domain_id: str,
    text: str,
    *,
    kind: str = "note",
    source: str = "session",
    clock=None,
) -> dict:
    """L1 轻量线索写入：仅允许追加到 inbox/notes/YYYY-MM-DD.md，不触碰正式区或索引。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise KCEError("INVALID_ARGUMENT", "知识根目录无效")
    if not isinstance(domain_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain_id):
        raise KCEError("INVALID_ARGUMENT", "域标识无效")
    if kind not in CLUE_KINDS:
        raise KCEError("INVALID_ARGUMENT", "线索类型必须为 decision、correction 或 note")
    if not isinstance(source, str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,64}", source.strip()):
        raise KCEError("INVALID_ARGUMENT", "线索来源标识无效")
    if not isinstance(text, str):
        raise KCEError("INVALID_ARGUMENT", "线索内容必须为字符串")
    cleaned = text.strip()
    if not cleaned or len(cleaned) > CLUE_MAX_CHARS:
        raise KCEError("INVALID_ARGUMENT", f"线索长度须在 1 至 {CLUE_MAX_CHARS} 字符之间")
    secret_hit = contains_secret_shape(cleaned)
    if secret_hit is not None:
        raise KCEError("FORBIDDEN", f"检测到疑似秘密形状（{secret_hit}），拒绝写入 L1 线索")
    if "\n" in cleaned or "\r" in cleaned or "\x00" in cleaned or cleaned.startswith("---"):
        raise KCEError("INVALID_ARGUMENT", "L1 线索须为单行纯文本，禁止换行或 frontmatter 注入")

    now = (clock or (lambda: datetime.now(timezone.utc)))()
    day = now.strftime("%Y-%m-%d")
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    relative = f"inbox/notes/{day}.md"

    notes_dir = _reject_symlink_chain(root, ("inbox", "notes"))
    notes_dir.mkdir(parents=True, exist_ok=True)
    target = safe_note_path(root, relative)

    line = f"- [{ts}] [{kind}] (source={source.strip()}) {cleaned}\n"
    if target.exists():
        existing = target.read_bytes().decode("utf-8")
        if "\r" in existing:
            existing = existing.replace("\r\n", "\n")
        if not existing.endswith("\n"):
            existing += "\n"
        updated = existing + line
    else:
        header = f"# Personal Clues ({day}, domain={domain_id})\n\n"
        updated = header + line

    raw = updated.encode("utf-8")
    if len(raw) > NOTE_LIMIT:
        raise KCEError("BUDGET_EXCEEDED", "当日 L1 线索文件超过大小上限")
    target.write_bytes(raw)
    line_count = sum(1 for row in updated.splitlines() if row.startswith("- ["))
    return dict(
        relative=relative,
        sha256=hashlib.sha256(raw).hexdigest(),
        line_count=line_count,
        layer="L1_clue",
        formal_indexed=False,
    )


def scan_pending_drafts(root: Path, authority, *, include_diff: bool = True) -> list[dict]:
    """扫描 inbox/*.md 待审核 L2 草稿（自动排除 inbox/notes L1 线索与 inbox/rejected）。"""
    root = Path(root).resolve()
    inbox = _reject_symlink_chain(root, ("inbox",))
    if not inbox.is_dir():
        return []

    records_by_id = {
        rec["id"]: rec
        for rec in authority._state().get("records", {}).values()
    }
    items: list[dict] = []
    for entry in sorted(inbox.iterdir(), key=lambda p: p.name):
        if entry.is_dir() or entry.suffix.lower() != ".md":
            continue
        relative = f"inbox/{entry.name}"
        try:
            path = safe_note_path(root, relative)
            raw = read_note_bytes(path, NOTE_LIMIT)
            text = raw.decode("utf-8")
            sha = hashlib.sha256(raw).hexdigest()
            secret_hit = contains_secret_shape(text)
            metadata, body = parse_note(text)
            validate_agent_draft(metadata)
            asset_id = metadata.get("id")
            existing = records_by_id.get(asset_id) if asset_id else None
            if existing is not None and existing.get("state") == "active":
                target_rel = existing["relative"]
                expected_revision = int(existing["revision"])
                expected_checksum = existing["checksum"]
            else:
                target_rel = f"wiki/{entry.name}"
                expected_revision = 0
                expected_checksum = None

            diff_text = ""
            if include_diff:
                old_lines: list[str] = []
                if expected_revision > 0:
                    old_path = safe_note_path(root, target_rel)
                    if old_path.is_file():
                        old_lines = old_path.read_text(encoding="utf-8").splitlines(keepends=True)
                new_lines = text.splitlines(keepends=True)
                diff_text = "".join(
                    difflib.unified_diff(old_lines, new_lines, fromfile=target_rel, tofile=relative, n=2)
                )

            items.append(dict(
                draft=relative,
                target=target_rel,
                asset_id=asset_id,
                title=metadata.get("title", ""),
                sources=list(metadata.get("sources") or []),
                expected_revision=expected_revision,
                expected_checksum=expected_checksum,
                draft_sha256=sha,
                secret_blocked=secret_hit is not None,
                secret_reason=secret_hit,
                valid=secret_hit is None,
                error=f"检测到疑似秘密形状（{secret_hit}）" if secret_hit else None,
                diff=diff_text,
            ))
        except KCEError as err:
            items.append(dict(
                draft=relative,
                target=f"wiki/{entry.name}",
                asset_id=None,
                title="",
                sources=[],
                expected_revision=0,
                expected_checksum=None,
                draft_sha256="",
                secret_blocked=False,
                secret_reason=None,
                valid=False,
                error=f"{err.code}: {err}",
                diff="",
            ))
    return items


async def review_draft_batch(
    authority,
    *,
    decisions: dict[str, str],
    backend,
    indexer=None,
    derived_fts=None,
    normalizer=None,
) -> dict:
    """按个人审核决定批量处理 L2 草稿（approve / reject / skip），严格走 PublicationAuthority CAS。"""
    if not isinstance(decisions, dict):
        raise KCEError("INVALID_ARGUMENT", "批量审核决定必须为字典")
    for rel, action in decisions.items():
        if not isinstance(rel, str) or not rel.startswith("inbox/") or rel.startswith("inbox/notes/"):
            raise KCEError("FORBIDDEN", "批量审核仅允许操作 inbox 根目录 L2 草稿，禁止越权路径或 L1 线索")
        if action not in {"approve", "reject", "skip"}:
            raise KCEError("INVALID_ARGUMENT", f"不支持的审核动作: {action}")

    root = authority.root
    pending = {item["draft"]: item for item in scan_pending_drafts(root, authority, include_diff=False)}
    approved, rejected, skipped, errors = [], [], [], []
    norm = normalizer or (lambda _root: None)
    idx = indexer or (lambda: _noop_async())

    for rel, action in decisions.items():
        if action == "skip":
            skipped.append(dict(draft=rel, status="skipped"))
            continue

        draft_path = safe_note_path(root, rel)
        if not draft_path.is_file():
            errors.append(dict(draft=rel, code="NOT_FOUND", message="草稿不存在"))
            continue

        if action == "reject":
            rejected_dir = _reject_symlink_chain(root, ("inbox", "rejected"))
            rejected_dir.mkdir(parents=True, exist_ok=True)
            dest = safe_note_path(root, f"inbox/rejected/{draft_path.name}")
            if dest.exists():
                stem, suffix = draft_path.stem, draft_path.suffix
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                dest = safe_note_path(root, f"inbox/rejected/{stem}-{stamp}{suffix}")
            draft_path.replace(dest)
            rejected.append(dict(draft=rel, moved_to=dest.relative_to(root).as_posix(), status="rejected"))
            continue

        # action == "approve"
        info = pending.get(rel)
        if info is None or info.get("secret_blocked"):
            raise KCEError("FORBIDDEN", f"草稿包含疑似秘密形状，禁止批准发布: {rel}")
        if not info.get("valid"):
            raise KCEError("INVALID_ARGUMENT", f"草稿校验失败，禁止批准: {info.get('error')}")

        candidate = authority.prepare(
            rel,
            info["target"],
            normalizer=norm,
            asset_id=info["asset_id"] if info["expected_revision"] > 0 else None,
            expected_revision=info["expected_revision"],
            expected_checksum=info["expected_checksum"],
        )
        result = await authority.approve(
            candidate["candidate_id"],
            candidate["sha256"],
            indexer=idx,
            backend=backend,
        )
        approved.append(dict(
            draft=rel,
            target=info["target"],
            id=result["id"],
            revision=result["revision"],
            checksum=result["checksum"],
            status="approved",
        ))

    fts_synced = False
    if derived_fts is not None and approved:
        derived_fts.sync(authority)
        fts_synced = True

    return dict(
        approved=approved,
        rejected=rejected,
        skipped=skipped,
        errors=errors,
        fts_synced=fts_synced,
    )


async def _noop_async():
    return None


def search_unreviewed_drafts(
    root: Path,
    query: str,
    *,
    max_hints: int = 3,
    max_chars: int = 240,
) -> list[dict]:
    """在 draft_visible 模式下只读检索 L1 线索与未审 L2 草稿；绝不混入正式 hits，自动拦截秘密形状。"""
    from .derived_fts import query_tokens, tokenize_text

    if not isinstance(query, str) or not query.strip() or max_hints <= 0:
        return []
    q_toks = set(query_tokens(query))
    if not q_toks:
        return []

    root = Path(root).resolve()
    inbox = root / "inbox"
    if inbox.is_symlink() or is_junction(inbox) or not inbox.is_dir():
        return []

    candidates: list[tuple[int, str, dict]] = []

    # 1) 扫描 L1 线索（inbox/notes/*.md，按日期倒序）
    notes_dir = inbox / "notes"
    if notes_dir.is_dir() and not notes_dir.is_symlink() and not is_junction(notes_dir):
        for entry in sorted(notes_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if entry.is_dir() or entry.is_symlink() or is_junction(entry) or entry.suffix.lower() != ".md":
                continue
            rel = f"inbox/notes/{entry.name}"
            try:
                path = safe_note_path(root, rel)
                raw = read_note_bytes(path, NOTE_LIMIT)
                text = raw.decode("utf-8")
            except (KCEError, UnicodeDecodeError, OSError):
                continue
            file_sha = hashlib.sha256(raw).hexdigest()
            for line in reversed(text.splitlines()):
                if not line.startswith("- ["):
                    continue
                if contains_secret_shape(line) is not None:
                    continue
                line_toks = set(tokenize_text(line))
                overlap = len(q_toks & line_toks)
                if overlap == 0:
                    continue
                snippet = line[: max_chars - 1] + "…" if len(line) > max_chars else line
                candidates.append((
                    overlap,
                    rel,
                    dict(
                        relative=rel,
                        layer="L1_clue",
                        trust="unreviewed_draft",
                        snippet=snippet,
                        matched_terms=overlap,
                        sha256=file_sha,
                    ),
                ))

    # 2) 扫描待审 L2 草稿（inbox/*.md，自动排除 inbox/notes 与 inbox/rejected）
    for entry in sorted(inbox.iterdir(), key=lambda p: p.name):
        if entry.is_dir() or entry.is_symlink() or is_junction(entry) or entry.suffix.lower() != ".md":
            continue
        rel = f"inbox/{entry.name}"
        try:
            path = safe_note_path(root, rel)
            raw = read_note_bytes(path, NOTE_LIMIT)
            text = raw.decode("utf-8")
        except (KCEError, UnicodeDecodeError, OSError):
            continue
        if contains_secret_shape(text) is not None:
            continue
        try:
            metadata, body = parse_note(text)
            title = str(metadata.get("title") or "")
        except KCEError:
            title, body = "", text
        doc_toks = set(tokenize_text(title + " " + body))
        overlap = len(q_toks & doc_toks)
        if overlap == 0:
            continue
        compact = re.sub(r"\s+", " ", (title + ": " + body).strip())
        snippet = compact[: max_chars - 1] + "…" if len(compact) > max_chars else compact
        candidates.append((
            overlap,
            rel,
            dict(
                relative=rel,
                layer="L2_draft",
                trust="unreviewed_draft",
                snippet=snippet,
                matched_terms=overlap,
                sha256=hashlib.sha256(raw).hexdigest(),
            ),
        ))

    candidates.sort(key=lambda row: (-row[0], row[1]))
    return [item for _, _, item in candidates[:max_hints]]


_ANSI_RESET = "\x1b[0m"
_ANSI_BOLD = "\x1b[1m"
_ANSI_RED = "\x1b[31m"
_ANSI_GREEN = "\x1b[32m"
_ANSI_YELLOW = "\x1b[33m"
_ANSI_CYAN = "\x1b[36m"


def format_colored_diff(diff_text: str, *, color: bool = True, max_lines: int = 120) -> str:
    """将 unified diff 渲染为终端友好输出（可选 ANSI 颜色与行数上限）。"""
    if not diff_text:
        return "(no diff)"
    lines = diff_text.splitlines()
    truncated = 0
    if max_lines > 0 and len(lines) > max_lines:
        truncated = len(lines) - max_lines
        lines = lines[:max_lines]
    rendered: list[str] = []
    for line in lines:
        if not color:
            rendered.append(line)
            continue
        if line.startswith("+++") or line.startswith("---"):
            rendered.append(f"{_ANSI_BOLD}{line}{_ANSI_RESET}")
        elif line.startswith("@@"):
            rendered.append(f"{_ANSI_CYAN}{line}{_ANSI_RESET}")
        elif line.startswith("+"):
            rendered.append(f"{_ANSI_GREEN}{line}{_ANSI_RESET}")
        elif line.startswith("-"):
            rendered.append(f"{_ANSI_RED}{line}{_ANSI_RESET}")
        else:
            rendered.append(line)
    if truncated:
        tail = f"... ({truncated} more diff lines truncated)"
        rendered.append(f"{_ANSI_YELLOW}{tail}{_ANSI_RESET}" if color else tail)
    return "\n".join(rendered)


async def interactive_review_drafts(
    authority,
    *,
    backend,
    indexer=None,
    derived_fts=None,
    normalizer=None,
    color: bool = True,
    input_fn=None,
    output_fn=None,
    require_tty: bool = True,
    max_diff_lines: int = 120,
) -> dict:
    """交互式终端批量审核（KCE-P07）：彩色 diff + y/n/s/q + 审批前实时 SHA-256 CAS 复核。"""
    if input_fn is None:
        if require_tty and not sys.stdin.isatty():
            raise KCEError("INVALID_ARGUMENT", "交互式审核需要 TTY 终端（非交互管道请使用 --approve/--reject 或 --dry-run）")

        def _stdin_input(prompt: str) -> str:
            sys.stderr.write(prompt)
            sys.stderr.flush()
            line = sys.stdin.readline()
            if line == "":
                raise EOFError
            return line.rstrip("\r\n")

        read_input = _stdin_input
    else:
        read_input = input_fn

    def write_out(text: str) -> None:
        if output_fn is not None:
            output_fn(text)
        else:
            sys.stderr.write(text + "\n")
            sys.stderr.flush()

    root = authority.root
    pending = scan_pending_drafts(root, authority, include_diff=True)
    if not pending:
        write_out("No pending L2 drafts in inbox/.")
        return dict(
            approved=[],
            rejected=[],
            skipped=[],
            errors=[],
            quit_early=False,
            fts_synced=False,
            reviewed_count=0,
        )

    approved: list[dict] = []
    rejected: list[dict] = []
    skipped: list[dict] = []
    errors: list[dict] = []
    quit_early = False
    reviewed_count = 0
    total = len(pending)

    for idx, item in enumerate(pending, start=1):
        rel = item["draft"]
        target = item["target"]
        rev_label = "NEW" if item["expected_revision"] == 0 else f"rev {item['expected_revision']} -> {item['expected_revision'] + 1}"
        status_label = (
            f"SECRET BLOCKED ({item['secret_reason']})"
            if item.get("secret_blocked")
            else ("VALID" if item.get("valid") else f"INVALID ({item.get('error')})")
        )
        header = f"\n[{idx}/{total}] {rel} -> {target} ({rev_label}) | title: {item.get('title') or '(untitled)'} | status: {status_label}"
        write_out(f"{_ANSI_BOLD}{header}{_ANSI_RESET}" if color else header)
        write_out(format_colored_diff(item.get("diff", ""), color=color, max_lines=max_diff_lines))

        can_approve = bool(item.get("valid")) and not bool(item.get("secret_blocked"))
        prompt_text = (
            "Action [y]approve / [n]reject / [s]kip / [q]uit > "
            if can_approve
            else "Action [n]reject / [s]kip / [q]uit (approve blocked) > "
        )

        chosen: str | None = None
        while chosen is None:
            try:
                raw_choice = read_input(prompt_text)
            except (EOFError, KeyboardInterrupt):
                quit_early = True
                break
            ans = (raw_choice or "").strip().casefold()
            if ans in ("q", "quit"):
                quit_early = True
                break
            if ans in ("", "s", "skip"):
                chosen = "skip"
            elif ans in ("n", "no", "r", "reject"):
                chosen = "reject"
            elif ans in ("y", "yes", "a", "approve"):
                if not can_approve:
                    warn = f"FORBIDDEN: {rel} 含秘密形状或校验失败，禁止批准（请选择 n 拒绝、s 跳过或 q 退出）。"
                    write_out(f"{_ANSI_RED}{warn}{_ANSI_RESET}" if color else warn)
                    continue
                chosen = "approve"
            else:
                write_out("Invalid choice. Enter y (approve), n (reject), s (skip), or q (quit).")

        if quit_early:
            write_out("Review session ended early by user; remaining drafts untouched.")
            break

        reviewed_count += 1
        if chosen == "approve":
            # 审批前 TOCTOU / CAS 复核：确保用户审阅 diff 期间草稿字节未被外部篡改
            try:
                draft_path = safe_note_path(root, rel)
                current_raw = read_note_bytes(draft_path, NOTE_LIMIT)
                current_sha = hashlib.sha256(current_raw).hexdigest()
            except KCEError as err:
                errors.append(dict(draft=rel, code=err.code, message=str(err)))
                write_out(f"ERROR ({err.code}): {rel} 无法读取，已跳过。")
                continue
            if current_sha != item["draft_sha256"]:
                errors.append(dict(
                    draft=rel,
                    code="CONFLICT",
                    message="草稿在审阅期间被外部修改，拒绝静默批准，请重新运行审核查看最新 diff",
                ))
                msg = f"CONFLICT: {rel} changed on disk during review; skipped without approving."
                write_out(f"{_ANSI_RED}{msg}{_ANSI_RESET}" if color else msg)
                continue

        try:
            batch_res = await review_draft_batch(
                authority,
                decisions={rel: chosen},
                backend=backend,
                indexer=indexer,
                derived_fts=None,
                normalizer=normalizer,
            )
        except KCEError as err:
            errors.append(dict(draft=rel, code=err.code, message=str(err)))
            write_out(f"ERROR ({err.code}): {err}")
            continue

        approved.extend(batch_res["approved"])
        rejected.extend(batch_res["rejected"])
        skipped.extend(batch_res["skipped"])
        errors.extend(batch_res["errors"])

    fts_synced = False
    if derived_fts is not None and approved:
        derived_fts.sync(authority)
        fts_synced = True

    summary_line = (
        f"\nReview complete: {len(approved)} approved, {len(rejected)} rejected, "
        f"{len(skipped)} skipped, {len(errors)} error(s), fts_synced={fts_synced}."
    )
    write_out(f"{_ANSI_BOLD}{summary_line}{_ANSI_RESET}" if color else summary_line)

    return dict(
        approved=approved,
        rejected=rejected,
        skipped=skipped,
        errors=errors,
        quit_early=quit_early,
        fts_synced=fts_synced,
        reviewed_count=reviewed_count,
    )
