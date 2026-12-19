"""KCE-017：增量 Wiki 周期维护；仅生成脱敏草稿候选与周报，不自动发布或阻塞 A11 撤权。"""
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .._job_utils import (
    checked_subpath,
    inspect_git_root,
    parse_as_of_and_week,
    validate_independent_roots,
    write_temp_file,
)
from ..errors import KCEError
from ..knowledge import parse_note, read_note_bytes, safe_note_path
from ..publication.authority import NOTE_LIMIT, PublicationAuthority
from ..publication.io import checked
from ..validation import validate_knowledge
from .store import SchedulerStore, acquire_job_lock
from .._compat import is_junction

COMPILER_VERSION = "kce-wiki-maint-v1"
QUICK_SOFT_BYTES = 2400
BODY_SOFT_BYTES = 16000
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def _authority_stamp(authority: PublicationAuthority):
    return authority.commit_stamp()


def _parse_ref(ref: str) -> tuple[str, str | None]:
    if "@" in ref and not ref.startswith("@"):
        target, _, ver = ref.rpartition("@")
        if target and ver:
            return target, ver
    return ref, None


def _extract_sections(body: str) -> dict[str, str]:
    matches = list(HEADING_RE.finditer(body))
    sections: dict[str, str] = {}
    for idx, m in enumerate(matches):
        title = m.group(1).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        sections[title] = body[start:end].strip()
    return sections


def markdown_wiki_report(result: dict) -> str:
    lines = [
        f"# KCE Weekly Wiki Maintenance Report ({result['schedule_bucket']})",
        "",
        f"- domain_id: `{result['domain_id']}`",
        f"- job_id: `{result['job_id']}`",
        f"- as_of: `{result['as_of']}`",
        f"- compiler_version: `{result['compiler_version']}`",
        f"- git_mode: `{result['git_mode']}`",
        f"- auto_published: `{str(result['auto_published']).lower()}`",
        f"- scanned_notes: `{result['scanned_notes']}`",
        f"- candidate_count: `{len(result['candidates'])}`",
        "",
        "## Maintenance Candidates (Draft-Only, Human Review Required)",
        "",
    ]
    if not result["candidates"]:
        lines.append("- None.")
    else:
        for cand in result["candidates"]:
            lines.append(
                f"- [{cand['severity']}] `{cand['note_id']}` (`{cand['reason']}`) "
                f"key=`{cand['candidate_key'][:12]}` detail=`{cand['summary']}`"
            )
    lines.append("")
    return "\n".join(lines)


def run_weekly_wiki_maintenance(
    knowledge_root: Path,
    runtime_root: Path,
    domain_id: str,
    *,
    schedule_bucket: str | None = None,
    as_of: datetime | date | None = None,
    require_git: bool = False,
) -> dict:
    """执行单域增量 Wiki 维护；仅输出草稿候选与脱敏周报，绝不修改已审知识。"""
    k_root, r_root = validate_independent_roots(
        [("知识", knowledge_root), ("运行", runtime_root)],
        message="知识与运行目录必须独立",
    )
    as_of_dt, bucket = parse_as_of_and_week(as_of, schedule_bucket)
    as_of_date = as_of_dt.date()

    with acquire_job_lock(r_root, domain_id, "wiki_weekly"):
        started_at = datetime.now(timezone.utc).isoformat()
        kb_head = inspect_git_root(k_root, require_git=require_git)
        git_mode = "git-commit" if kb_head is not None else "content-snapshot-not-git-commit"

        control_dir = checked(k_root, ".knowledge")
        policy_path = checked(k_root, ".knowledge/review-policy.json")
        state_path = checked(k_root, ".knowledge/publications.json")
        authority = None
        start_stamp = None
        records = {}
        digest_pairs: list[tuple[str, str]] = []
        if policy_path.exists() or state_path.exists() or (control_dir.exists() and any(control_dir.iterdir())):
            authority = PublicationAuthority(k_root, domain_id)
            start_stamp = _authority_stamp(authority)
            records = dict(authority._state()["records"])
            digest_pairs.append((".knowledge/publications.json", start_stamp[2]))

        notes: dict[str, dict] = {}

        def _refuse(err):
            raise err

        for directory, dirs, files in os.walk(k_root, followlinks=False, onerror=_refuse):
            for name in dirs + files:
                child = Path(directory) / name
                if child.is_symlink() or is_junction(child):
                    raise KCEError("FORBIDDEN", "知识目录不允许链接")
            dirs[:] = sorted(name for name in dirs if name not in {".git", ".obsidian", ".knowledge", "inbox"})
            for name in sorted(files):
                if not name.lower().endswith(".md"):
                    continue
                path = Path(directory) / name
                rel = path.relative_to(k_root).as_posix()
                safe_note_path(k_root, rel)
                raw = read_note_bytes(path, NOTE_LIMIT)
                raw_sha = hashlib.sha256(raw).hexdigest()
                digest_pairs.append((rel, raw_sha))
                meta, body = parse_note(raw.decode("utf-8"))
                canonical = validate_knowledge(meta)
                rec = records.get(canonical["id"])
                if authority is not None and (rec is None or rec.get("state") != "active"):
                    continue
                sections = _extract_sections(body)
                related_derived = [
                    (item["target"], item.get("revision"))
                    for item in (canonical.get("related") or [])
                    if isinstance(item, dict) and item.get("type") == "derived_from"
                ]
                notes[canonical["id"]] = dict(
                    id=canonical["id"],
                    type=canonical.get("type", "concept"),
                    revision=canonical["revision"],
                    review_after=canonical.get("review_after"),
                    derived_from=related_derived,
                    sources=list(canonical.get("sources") or []),
                    sha256=raw_sha,
                    body_bytes=len(body.encode("utf-8")),
                    quick_bytes=len(sections.get("Quick Knowledge", "").encode("utf-8")),
                    section_names=sorted(sections.keys()),
                )

        if authority is not None and _authority_stamp(authority) != start_stamp:
            raise KCEError("CONFLICT", "Wiki 维护扫描期间发布权威已变更，终止输出")

        kb_snapshot_sha = hashlib.sha256(
            json.dumps(sorted(digest_pairs), ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        input_hash = hashlib.sha256(
            json.dumps(
                dict(
                    domain_id=domain_id,
                    kb_snapshot_sha=kb_snapshot_sha,
                    as_of=as_of_date.isoformat(),
                    compiler_version=COMPILER_VERSION,
                ),
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

        store = SchedulerStore(r_root, domain_id, create=True)
        existing = store.find_completed_wiki_run("wiki_weekly", input_hash, bucket)
        report_rel = f"reports/wiki/{bucket}.md"
        report_path = checked_subpath(r_root, report_rel, "Wiki 报告路径不允许链接")
        if existing is not None:
            if not report_path.is_file():
                raise KCEError("CONFLICT", "既有 Wiki 维护报告缺失")
            actual_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
            if actual_sha != existing["output_sha256"]:
                raise KCEError("CONFLICT", "既有 Wiki 维护报告已被外部篡改")
            reused = dict(existing["result"])
            reused["idempotent_reused"] = True
            return reused

        candidates: list[dict] = []
        for note_id, info in sorted(notes.items()):
            src_revs: list[str] = []
            for target_id, pinned_ver in info["derived_from"]:
                target_rec = records.get(target_id)
                target_note = notes.get(target_id)
                if target_note is not None:
                    src_revs.append(f"{target_id}@{target_note['revision']}")
                    if pinned_ver is not None and str(target_note["revision"]) != str(pinned_ver):
                        candidates.append(
                            _make_candidate(
                                note_id,
                                "stale_source",
                                "high",
                                src_revs,
                                f"derived_from={target_id}@{pinned_ver} current={target_note['revision']}",
                            )
                        )
                elif target_rec is not None and target_rec.get("state") != "active":
                    src_revs.append(f"{target_id}:{target_rec.get('state')}")
                    candidates.append(
                        _make_candidate(
                            note_id,
                            "stale_source",
                            "high",
                            src_revs,
                            f"derived_from={target_id} state={target_rec.get('state')}",
                        )
                    )

            review_after = info.get("review_after")
            if isinstance(review_after, str) and review_after:
                try:
                    if date.fromisoformat(review_after) < as_of_date:
                        candidates.append(
                            _make_candidate(
                                note_id,
                                "expired_review",
                                "medium",
                                src_revs,
                                f"review_after={review_after} < {as_of_date.isoformat()}",
                            )
                        )
                except ValueError:
                    pass

            if info["quick_bytes"] > QUICK_SOFT_BYTES or info["body_bytes"] > BODY_SOFT_BYTES:
                candidates.append(
                    _make_candidate(
                        note_id,
                        "oversized_wiki",
                        "low",
                        src_revs,
                        f"quick_bytes={info['quick_bytes']} body_bytes={info['body_bytes']}",
                    )
                )

            missing = [sec for sec in ("Quick Knowledge", "Evidence") if sec not in info["section_names"]]
            if missing:
                candidates.append(
                    _make_candidate(
                        note_id,
                        "missing_sections",
                        "medium",
                        src_revs,
                        f"missing={','.join(missing)}",
                    )
                )

        if authority is not None and _authority_stamp(authority) != start_stamp:
            raise KCEError("CONFLICT", "Wiki 维护写入前发布权威已变更，终止输出")

        job_id = "wiki-" + uuid4().hex
        result = dict(
            job_id=job_id,
            job_kind="wiki_weekly",
            domain_id=domain_id,
            schedule_bucket=bucket,
            as_of=as_of_date.isoformat(),
            compiler_version=COMPILER_VERSION,
            git_mode=git_mode,
            knowledge_head=kb_head,
            knowledge_snapshot_sha256=kb_snapshot_sha,
            input_hash=input_hash,
            status="completed",
            auto_published=False,
            idempotent_reused=False,
            scanned_notes=len(notes),
            candidates=candidates,
            report_path=report_rel,
        )
        report_bytes = markdown_wiki_report(result).encode("utf-8")
        output_sha = hashlib.sha256(report_bytes).hexdigest()
        temp_path = write_temp_file(report_path, report_bytes)
        temp_path.replace(report_path)

        store.save_wiki_run(
            dict(
                job_id=job_id,
                job_kind="wiki_weekly",
                schedule_bucket=bucket,
                input_hash=input_hash,
                knowledge_head=kb_head,
                knowledge_snapshot_sha256=kb_snapshot_sha,
                status="completed",
                started_at=started_at,
                finished_at=datetime.now(timezone.utc).isoformat(),
                output_ref=report_rel,
                output_sha256=output_sha,
                result=result,
            ),
            candidates,
        )
        return result


def _make_candidate(note_id: str, reason: str, severity: str, src_revs: list[str], summary: str) -> dict:
    key_payload = json.dumps(
        dict(note_id=note_id, reason=reason, source_revision_set=sorted(src_revs), compiler_version=COMPILER_VERSION),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return dict(
        candidate_key=hashlib.sha256(key_payload.encode("utf-8")).hexdigest(),
        note_id=note_id,
        reason=reason,
        severity=severity,
        source_revision_set=sorted(src_revs),
        compiler_version=COMPILER_VERSION,
        action="draft_review_recommended",
        auto_published=False,
        summary=summary,
    )
