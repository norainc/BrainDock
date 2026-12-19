"""个人 Skill 孵化器（KCE-P05）：执行“四问过滤器”，从高频经验孵化个人专属 Skill 草稿。

核心规则：
- 四个维度（repeated_3x / strong_personal_preference / cross_project_reuse / verifiable_dod）
  至少满足 3 项才允许生成 Skill 草稿；否则明确建议保留在普通 Wiki 笔记中，防止 Skill 膨胀；
- 仅在 capability_root/drafts/<skill_id>.md 生成 status: draft 草稿，绝不自动激活或覆盖既有草稿。
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sqlite3

from .derived_fts import is_cjk_bigram, query_tokens
from .errors import KCEError
from .knowledge import read_note_bytes, safe_note_path
from .personal_governance import contains_secret_shape
from ._compat import is_junction

FOUR_QUESTIONS = (
    "repeated_3x",
    "strong_personal_preference",
    "cross_project_reuse",
    "verifiable_dod",
)
SKILL_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,48}$")
NOTE_LIMIT = 1024 * 1024


def evaluate_four_question_filter(criteria: dict) -> dict:
    """校验并计算四问过滤器得分；至少满足 3/4 项才允许孵化为 Skill。"""
    if not isinstance(criteria, dict) or set(criteria) != set(FOUR_QUESTIONS):
        raise KCEError("INVALID_ARGUMENT", "四问过滤器必须完整包含 4 项布尔条件")
    if any(type(criteria[key]) is not bool for key in FOUR_QUESTIONS):
        raise KCEError("INVALID_ARGUMENT", "四问过滤器每项必须为布尔值")
    passed = [key for key in FOUR_QUESTIONS if criteria[key]]
    failed = [key for key in FOUR_QUESTIONS if not criteria[key]]
    eligible = len(passed) >= 3
    return dict(
        eligible=eligible,
        score=len(passed),
        total=len(FOUR_QUESTIONS),
        passed=passed,
        failed=failed,
        recommendation="graduate_to_skill_draft" if eligible else "keep_as_wiki_note",
    )


def suggest_skill_candidates(
    knowledge_root: Path,
    runtime_root: Path,
    domain_id: str,
    *,
    min_occurrences: int = 3,
    limit: int = 10,
) -> dict:
    """扫描 L1 重复线索与脱敏观测高频命中，识别满足“高频重复”的潜在个人 Skill 候选。"""
    if type(min_occurrences) is not int or min_occurrences < 1:
        raise KCEError("INVALID_ARGUMENT", "最小重复次数须为正整数")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise KCEError("INVALID_ARGUMENT", "候选上限无效")

    knowledge_root = Path(knowledge_root).resolve()
    runtime_root = Path(runtime_root).resolve()

    # 1) 扫描 L1 线索（inbox/notes/*.md），统计重复出现的实词/主题
    term_counts: Counter[str] = Counter()
    term_examples: dict[str, list[str]] = {}
    notes_dir = knowledge_root / "inbox" / "notes"
    if notes_dir.is_dir() and not notes_dir.is_symlink() and not is_junction(notes_dir):
        for entry in sorted(notes_dir.iterdir(), key=lambda p: p.name):
            if entry.is_dir() or entry.is_symlink() or is_junction(entry) or entry.suffix.lower() != ".md":
                continue
            rel = f"inbox/notes/{entry.name}"
            try:
                path = safe_note_path(knowledge_root, rel)
                text = read_note_bytes(path, NOTE_LIMIT).decode("utf-8")
            except (KCEError, UnicodeDecodeError, OSError):
                continue
            for line in text.splitlines():
                if not line.startswith("- [") or contains_secret_shape(line) is not None:
                    continue
                # 提取正文部分（去掉时间戳/标签前缀）
                body = re.sub(r"^- \[[^\]]+\]\s*\[[^\]]+\]\s*\([^)]+\)\s*", "", line).strip()
                toks = sorted({t for t in query_tokens(body) if is_cjk_bigram(t) or len(t) >= 3})
                for tok in toks:
                    term_counts[tok] += 1
                    bucket = term_examples.setdefault(tok, [])
                    if len(bucket) < 3 and rel not in bucket:
                        bucket.append(rel)

    ranked = sorted(
        ((tok, count) for tok, count in term_counts.items() if count >= min_occurrences),
        key=lambda item: (-item[1], item[0]),
    )[:limit]
    clue_candidates = [
        dict(topic=tok, occurrences=count, source="L1_clues", sample_files=term_examples.get(tok, []))
        for tok, count in ranked
    ]

    # 2) 可选读取同域 observatory.sqlite3 高频命中知识资产（只读、缺失降级）
    obs_candidates: list[dict] = []
    obs_db = runtime_root / "observatory.sqlite3"
    if obs_db.is_file() and not obs_db.is_symlink():
        try:
            con = sqlite3.connect(f"file:{obs_db.as_posix()}?mode=ro", uri=True, timeout=5)
            try:
                rows = con.execute(
                    "SELECT asset_id, COUNT(*) AS cnt FROM event_log "
                    "WHERE domain = ? AND asset_kind = 'knowledge' AND asset_id IS NOT NULL "
                    "AND event_type IN ('knowledge.read', 'knowledge.retrieved', 'knowledge.applied') "
                    "GROUP BY asset_id HAVING cnt >= ? ORDER BY cnt DESC LIMIT ?",
                    (domain_id, min_occurrences, limit),
                ).fetchall()
                obs_candidates = [
                    dict(asset_id=row[0], occurrences=int(row[1]), source="observatory")
                    for row in rows
                ]
            finally:
                con.close()
        except sqlite3.Error:
            obs_candidates = []

    return dict(
        min_occurrences=min_occurrences,
        clue_candidates=clue_candidates,
        observatory_candidates=obs_candidates,
    )


def propose_personal_skill(
    capability_root: Path,
    *,
    skill_id: str,
    title: str,
    when_to_use: str,
    steps: list[str],
    verification: str,
    rollback: str,
    criteria: dict,
    source_refs: list[str],
    forbidden: list[str] | None = None,
    clock=None,
) -> dict:
    """经四问过滤器核验后，在 capability_root/drafts/ 生成个人专属声明式 Skill 草稿。"""
    capability_root = Path(capability_root).resolve()
    if capability_root.is_symlink() or is_junction(capability_root) or not capability_root.is_dir():
        raise KCEError("FORBIDDEN", "能力根目录无效或为符号链接")
    if not isinstance(skill_id, str) or not SKILL_ID_RE.fullmatch(skill_id):
        raise KCEError("INVALID_ARGUMENT", "skill_id 须为 3-49 位小写字母/数字/连字符")
    if not all(isinstance(v, str) and v.strip() for v in (title, when_to_use, verification, rollback)):
        raise KCEError("INVALID_ARGUMENT", "title、when_to_use、verification 与 rollback 均不可为空")
    if not isinstance(steps, list) or not steps or any(not isinstance(s, str) or not s.strip() for s in steps):
        raise KCEError("INVALID_ARGUMENT", "steps 须为非空字符串列表")
    if not isinstance(source_refs, list) or not source_refs or any(not isinstance(s, str) or not s.strip() for s in source_refs):
        raise KCEError("INVALID_ARGUMENT", "source_refs 须至少包含一个来源引用")
    forbidden_list = list(forbidden or [])
    if any(not isinstance(f, str) or not f.strip() for f in forbidden_list):
        raise KCEError("INVALID_ARGUMENT", "forbidden 条目无效")

    # 秘密形状拦截
    joined = "\n".join([title, when_to_use, *steps, verification, rollback, *source_refs, *forbidden_list])
    secret_hit = contains_secret_shape(joined)
    if secret_hit is not None:
        raise KCEError("FORBIDDEN", f"Skill 草稿包含疑似秘密形状（{secret_hit}），拒绝生成")

    # 四问过滤器硬门禁（至少 3/4 项）
    filt = evaluate_four_question_filter(criteria)
    if not filt["eligible"]:
        raise KCEError(
            "INVALID_ARGUMENT",
            f"未通过四问过滤器（仅满足 {filt['score']}/4 项，缺失 {','.join(filt['failed'])}），建议保留为普通 Wiki 笔记",
        )

    drafts_dir = capability_root / "drafts"
    if drafts_dir.is_symlink() or is_junction(drafts_dir):
        raise KCEError("FORBIDDEN", "drafts 目录不允许符号链接")
    drafts_dir.mkdir(parents=True, exist_ok=True)
    rel = f"drafts/{skill_id}.md"
    dest = safe_note_path(capability_root, rel)
    if dest.exists():
        raise KCEError("CONFLICT", f"Skill 草稿已存在，拒绝覆盖: {rel}")

    now = (clock or (lambda: datetime.now(timezone.utc)))().strftime("%Y-%m-%d")
    steps_md = "\n".join(f"{idx}. {step.strip()}" for idx, step in enumerate(steps, 1))
    sources_md = "\n".join(f"- {ref.strip()}" for ref in source_refs)
    forbidden_md = "\n".join(f"- {item.strip()}" for item in forbidden_list) if forbidden_list else "- 遵循 BrainDock 默认安全红线（不写密钥、不绕过审核）。"

    content = (
        "---\n"
        f"id: {skill_id}\n"
        f"title: \"{title.strip().replace(chr(34), '')}\"\n"
        "kind: personal-skill\n"
        "status: draft\n"
        f"drafted_at: {now}\n"
        f"filter_score: \"{filt['score']}/4\"\n"
        "---\n\n"
        f"# Skill: {skill_id}（{title.strip()}）\n\n"
        f"**什么时候用**：{when_to_use.strip()}\n\n"
        "## 执行步骤\n"
        f"{steps_md}\n\n"
        "## 完成定义与验收\n"
        f"{verification.strip()}\n\n"
        "## 回滚方法\n"
        f"{rollback.strip()}\n\n"
        "## 禁区\n"
        f"{forbidden_md}\n\n"
        "## 来源依据\n"
        f"{sources_md}\n"
    )
    raw = content.encode("utf-8")
    dest.write_bytes(raw)
    return dict(
        skill_id=skill_id,
        relative=rel,
        status="draft",
        sha256=hashlib.sha256(raw).hexdigest(),
        filter=filt,
    )
