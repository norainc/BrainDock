"""BrainDock 个人工作台只读体检（status）与零常驻单文件静态总览页（overview）。"""
from __future__ import annotations

from datetime import datetime, timezone
import html
from pathlib import Path
import sqlite3

from ._compat import is_junction
from .deployment import load_deployment
from .derived_fts import _stamp_digest
from .errors import KCEError
from .external_skills import verify_and_restore_external_skills
from .personal_governance import scan_pending_drafts
from .publication.authority import PublicationAuthority
from .semantic_slot import inspect_semantic_readonly
from .skill_incubator import suggest_skill_candidates


def _inspect_fts_readonly(fts_path: Path, domain_id: str, expected_stamp: str) -> dict:
    if not fts_path.is_file() or fts_path.is_symlink() or is_junction(fts_path):
        return dict(exists=False, indexed_notes=0, synced=False)
    try:
        con = sqlite3.connect(f"file:{fts_path.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            count = int(con.execute("SELECT COUNT(*) FROM docs").fetchone()[0])
            synced = (
                meta.get("domain_id") == domain_id
                and meta.get("commit_stamp_sha256") == expected_stamp
            )
            return dict(exists=True, indexed_notes=count, synced=synced)
        finally:
            con.close()
    except sqlite3.Error:
        return dict(exists=True, indexed_notes=0, synced=False)


def workspace_status(config_path: Path) -> dict:
    """只读扫描个人工作台健康度：零写操作、不泄露笔记正文或秘密。"""
    cfg = Path(config_path).resolve()
    deployment = load_deployment(cfg)
    authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)
    state = authority._state()
    records = state.get("records", {})
    approved_rules = [
        dict(id=rec["id"], path=rec.get("relative", ""), revision=rec.get("revision", 1))
        for rec in records.values()
        if isinstance(rec, dict) and rec.get("state") == "active"
    ]
    approved_rules.sort(key=lambda item: item["id"])
    revoked_count = sum(
        1 for rec in records.values() if isinstance(rec, dict) and rec.get("state") in ("revoked", "deleted")
    )

    stamp_sha = _stamp_digest(authority.commit_stamp())
    fts_info = _inspect_fts_readonly(
        deployment.runtime_root / "derived_fts.sqlite3",
        deployment.domain_id,
        stamp_sha,
    )
    semantic_info = inspect_semantic_readonly(
        deployment.runtime_root / "semantic_vectors.sqlite3",
        deployment.domain_id,
        stamp_sha,
    )

    pending_l2 = len(scan_pending_drafts(deployment.knowledge_root, authority, include_diff=False))
    notes_dir = deployment.knowledge_root / "inbox" / "notes"
    pending_l1 = (
        sum(
            1
            for entry in notes_dir.iterdir()
            if entry.is_file() and not entry.is_symlink() and not is_junction(entry) and entry.suffix.lower() == ".md"
        )
        if notes_dir.is_dir() and not notes_dir.is_symlink() and not is_junction(notes_dir)
        else 0
    )

    ext_skills = verify_and_restore_external_skills(
        deployment.capability_root,
        materialize_active=False,
    )
    sop = suggest_skill_candidates(
        deployment.knowledge_root,
        deployment.runtime_root,
        deployment.domain_id,
        min_occurrences=3,
        limit=10,
    )
    sop_topics = [item["topic"] for item in sop.get("clue_candidates", [])]

    recommendations: list[str] = []
    if not fts_info["exists"] or not fts_info["synced"]:
        recommendations.append("Run `braindock restore` to rebuild or sync the derived FTS5 index.")
    if not ext_skills["ok"]:
        recommendations.append("External skill archive integrity drift detected; inspect before restoring.")
    if pending_l2 > 0 or pending_l1 > 0:
        recommendations.append(
            f"Run `batch-review` to inspect {pending_l2} pending L2 draft(s) and {pending_l1} L1 clue file(s)."
        )
    if sop_topics:
        recommendations.append(
            f"{len(sop_topics)} recurring topic(s) reached >=3 occurrences; consider `braindock skill propose`."
        )
    if not recommendations:
        recommendations.append("Workspace is healthy and synced.")

    return dict(
        domain_id=deployment.domain_id,
        config=cfg.as_posix(),
        knowledge_root=deployment.knowledge_root.as_posix(),
        capability_root=deployment.capability_root.as_posix(),
        runtime_root=deployment.runtime_root.as_posix(),
        access_epoch=int(state.get("access_epoch", 0)),
        knowledge=dict(
            approved_rules=len(approved_rules),
            revoked_rules=revoked_count,
            pending_l1_files=pending_l1,
            pending_l2_drafts=pending_l2,
            rules_preview=approved_rules[:20],
        ),
        fts=fts_info,
        semantic=semantic_info,
        external_skills=dict(
            ok=ext_skills["ok"],
            archived_count=len(ext_skills["restored"]),
            reference_count=len(ext_skills["reference_only"]),
            failed_count=len(ext_skills["failed"]),
            archived_ids=[item["id"] for item in ext_skills["restored"]],
            reference_ids=[item["id"] for item in ext_skills["reference_only"]],
        ),
        sop_candidates=dict(
            count=len(sop_topics),
            top_topics=sop_topics[:10],
        ),
        healthy=bool(fts_info["exists"] and fts_info["synced"] and ext_skills["ok"]),
        recommendations=recommendations,
    )


def _escape(value: object) -> str:
    return html.escape(str(value), quote=True)


def render_workspace_overview(config_path: Path, *, output_path: Path | None = None) -> dict:
    """按需生成零常驻、无外链、严格转义的单文件静态 HTML 总览页。"""
    status = workspace_status(config_path)
    runtime_root = Path(status["runtime_root"])
    runtime_root.mkdir(parents=True, exist_ok=True)
    raw_target = Path(output_path) if output_path is not None else (runtime_root / "overview.html")
    for part in (raw_target, *raw_target.parents):
        if part.is_symlink() or is_junction(part):
            raise KCEError("FORBIDDEN", "总览输出路径不允许符号链接")
    target = raw_target.resolve()

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    health_badge = "HEALTHY" if status["healthy"] else "ACTION NEEDED"
    health_class = "ok" if status["healthy"] else "warn"

    rules_rows = "".join(
        f"<tr><td><code>{_escape(r['id'])}</code></td><td><code>{_escape(r['path'])}</code></td><td>v{_escape(r['revision'])}</td></tr>"
        for r in status["knowledge"]["rules_preview"]
    ) or "<tr><td colspan='3' class='muted'>No approved formal rules yet.</td></tr>"

    skill_items = "".join(
        f"<li><span class='pill ok'>archived</span> <code>{_escape(sid)}</code></li>"
        for sid in status["external_skills"]["archived_ids"]
    ) + "".join(
        f"<li><span class='pill'>reference</span> <code>{_escape(sid)}</code></li>"
        for sid in status["external_skills"]["reference_ids"]
    ) or "<li class='muted'>No external skills registered yet.</li>"

    sop_items = "".join(
        f"<span class='chip'>{_escape(t)}</span>" for t in status["sop_candidates"]["top_topics"]
    ) or "<span class='muted'>No recurring topics (&ge;3&times;) yet.</span>"

    rec_items = "".join(f"<li>{_escape(r)}</li>" for r in status["recommendations"])

    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>BrainDock Overview — {_escape(status['domain_id'])}</title>
<style>
:root {{ color-scheme: light dark; --bg:#0f172a; --card:#1e293b; --fg:#e2e8f0; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --border:#334155; }}
@media (prefers-color-scheme: light) {{ :root {{ --bg:#f8fafc; --card:#ffffff; --fg:#0f172a; --muted:#64748b; --accent:#0284c7; --ok:#16a34a; --warn:#d97706; --border:#e2e8f0; }} }}
body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; background:var(--bg); color:var(--fg); margin:0; padding:24px; line-height:1.5; }}
.wrap {{ max-width:960px; margin:0 auto; }}
header {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:20px; }}
h1 {{ margin:0; font-size:1.5rem; }}
.badge {{ padding:4px 10px; border-radius:999px; font-size:0.78rem; font-weight:700; }}
.badge.ok {{ background:color-mix(in srgb, var(--ok) 20%, transparent); color:var(--ok); }}
.badge.warn {{ background:color-mix(in srgb, var(--warn) 20%, transparent); color:var(--warn); }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:20px; }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
.num {{ font-size:1.6rem; font-weight:700; color:var(--accent); }}
.label {{ font-size:0.82rem; color:var(--muted); }}
section {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:16px; }}
h2 {{ margin:0 0 10px; font-size:1.05rem; }}
table {{ width:100%; border-collapse:collapse; font-size:0.9rem; }}
th, td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--border); }}
.muted {{ color:var(--muted); }}
.pill {{ display:inline-block; padding:1px 7px; border-radius:6px; font-size:0.75rem; border:1px solid var(--border); margin-right:6px; }}
.pill.ok {{ border-color:var(--ok); color:var(--ok); }}
.chip {{ display:inline-block; padding:3px 9px; margin:3px; border-radius:999px; background:color-mix(in srgb, var(--accent) 16%, transparent); color:var(--accent); font-size:0.85rem; }}
footer {{ text-align:center; font-size:0.8rem; color:var(--muted); margin-top:20px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>BrainDock Overview &middot; <code>{_escape(status['domain_id'])}</code></h1>
      <div class="muted">Read-only static snapshot &middot; {_escape(generated_at)}</div>
    </div>
    <span class="badge {health_class}">{health_badge}</span>
  </header>
  <div class="grid">
    <div class="card"><div class="num">{status['knowledge']['approved_rules']}</div><div class="label">Approved Rules (epoch {status['access_epoch']})</div></div>
    <div class="card"><div class="num">{status['knowledge']['pending_l2_drafts']} / {status['knowledge']['pending_l1_files']}</div><div class="label">Pending L2 Drafts / L1 Clue Files</div></div>
    <div class="card"><div class="num">{status['fts']['indexed_notes']}</div><div class="label">FTS5 Indexed ({'synced' if status['fts']['synced'] else 'stale'})</div></div>
    <div class="card"><div class="num">{status['external_skills']['archived_count']} / {status['external_skills']['reference_count']}</div><div class="label">Skills (Archived / Reference)</div></div>
  </div>
  <section><h2>Next Actions</h2><ul>{rec_items}</ul></section>
  <section><h2>Approved Rules (Preview)</h2><table><thead><tr><th>ID</th><th>Path</th><th>Rev</th></tr></thead><tbody>{rules_rows}</tbody></table></section>
  <section><h2>External Skills</h2><ul>{skill_items}</ul></section>
  <section><h2>Recurring Topics (&ge;3&times; SOP Candidates)</h2><div>{sop_items}</div></section>
  <footer>BrainDock local static hub &middot; zero background daemon &middot; no raw note bodies or secrets rendered</footer>
</div>
</body>
</html>
"""
    raw = page.encode("utf-8")
    target.write_bytes(raw)
    return dict(
        output_path=target.as_posix(),
        size_bytes=len(raw),
        healthy=status["healthy"],
        status=status,
    )
