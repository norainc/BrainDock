"""只读 CLI；返回校验状态或聚合指标，不输出知识正文或完整配置。"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from uuid import uuid4

from ._job_utils import parse_cli_as_of
from .deployment import load_deployment
from .errors import KCEError
from .validation import validate_knowledge_files


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise KCEError("INVALID_ARGUMENT", "命令或参数无效")


def main(argv=None) -> int:
    request_id = "req-" + uuid4().hex
    parser = Parser(
        prog="braindock",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "BrainDock — Portable, guarded local-first knowledge & capability workbench\n\n"
            "Daily workspace:\n"
            "  init      Initialize an isolated personal workspace (+ .gitignore/.gitattributes)\n"
            "  status    Read-only health check (rules, pending drafts, FTS5, skills, SOPs)\n"
            "  restore   Offline 10s device revive (rebuild FTS5 + verify/restore skills)\n"
            "  overview  Generate read-only static HTML workspace hub (zero daemon)\n"
            "  harness   Check or safely merge Harness MCP config (dry-run by default)\n"
            "  skill     Manage personal SOP incubator (candidates/propose) & external skills\n"
            "  doctor    Validate deployment configuration\n\n"
            "Governance & maintenance:\n"
            "  review    Isolated human review gate (run via `python -I -m kce_core.entrypoints.reviewer`)\n"
            "  kb        Validate Markdown knowledge notes\n"
            "  report    Observatory read-only metrics report\n"
            "  job       Scheduled lineage / evolution / wiki maintenance jobs"
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--config", required=True)
    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--config", required=True)
    overview_cmd = commands.add_parser("overview")
    overview_cmd.add_argument("--config", required=True)
    overview_cmd.add_argument("--out")
    init_cmd = commands.add_parser("init")
    init_cmd.add_argument("--dir", required=True)
    init_cmd.add_argument("--domain", default="personal")
    init_cmd.add_argument("--harness", choices=["codex", "claude", "deepseek", "cursor"], default="codex")
    init_cmd.add_argument("--governance-mode", choices=["strict", "draft_visible"], default="draft_visible")
    skill_cmd = commands.add_parser("skill").add_subparsers(dest="skill_action", required=True)
    skill_cand = skill_cmd.add_parser("candidates")
    skill_cand.add_argument("--config", required=True)
    skill_cand.add_argument("--min-count", type=int, default=3)
    skill_prop = skill_cmd.add_parser("propose")
    skill_prop.add_argument("--config", required=True)
    skill_prop.add_argument("--id", required=True)
    skill_prop.add_argument("--title", required=True)
    skill_prop.add_argument("--when", required=True)
    skill_prop.add_argument("--step", action="append", required=True)
    skill_prop.add_argument("--verify", required=True)
    skill_prop.add_argument("--rollback", required=True)
    skill_prop.add_argument("--source", action="append", required=True)
    skill_prop.add_argument("--forbidden", action="append", default=[])
    skill_prop.add_argument("--repeated-3x", action="store_true")
    skill_prop.add_argument("--strong-preference", action="store_true")
    skill_prop.add_argument("--cross-project", action="store_true")
    skill_prop.add_argument("--verifiable-dod", action="store_true")
    skill_reg = skill_cmd.add_parser("register")
    skill_reg.add_argument("--config", required=True)
    skill_reg.add_argument("--id", required=True)
    skill_reg.add_argument("--mode", choices=["reference", "archived"], required=True)
    skill_reg.add_argument("--source-url", required=True)
    skill_reg.add_argument("--ref", required=True)
    skill_reg.add_argument("--license", required=True)
    skill_reg.add_argument("--local-source")
    skill_reg.add_argument("--sha256")
    skill_list = skill_cmd.add_parser("list")
    skill_list.add_argument("--config", required=True)
    restore_cmd = commands.add_parser("restore")
    restore_cmd.add_argument("--config", required=True)
    restore_cmd.add_argument("--harness", choices=["codex", "claude", "deepseek", "cursor"], default="codex")
    restore_cmd.add_argument("--governance-mode", choices=["strict", "draft_visible"], default="draft_visible")
    harness_cmd = commands.add_parser("harness").add_subparsers(dest="harness_action", required=True)
    harness_check = harness_cmd.add_parser("check")
    harness_check.add_argument("--config", required=True)
    harness_check.add_argument("--target", required=True)
    harness_check.add_argument("--harness", choices=["codex", "claude", "deepseek", "cursor"], default="codex")
    harness_install = harness_cmd.add_parser("install")
    harness_install.add_argument("--config", required=True)
    harness_install.add_argument("--target", required=True)
    harness_install.add_argument("--harness", choices=["codex", "claude", "deepseek", "cursor"], default="codex")
    harness_install.add_argument("--governance-mode", choices=["strict", "draft_visible"], default="draft_visible")
    harness_install.add_argument("--apply", action="store_true")
    harness_install.add_argument("--no-backup", action="store_true")
    kb = commands.add_parser("kb").add_subparsers(dest="action", required=True)
    kb.add_parser("validate").add_argument("--file", action="append", required=True)
    report = commands.add_parser("report")
    report.add_argument("--config", required=True)
    report.add_argument("--period", choices=("day", "week"), default="day")
    report.add_argument("--date")
    report.add_argument("--format", choices=("json", "markdown", "html"), default="json")
    job = commands.add_parser("job").add_subparsers(dest="job_action", required=True)
    job_run = job.add_parser("run")
    job_run.add_argument("--config", required=True)
    job_run.add_argument("--kind", choices=("lineage", "evolution", "wiki", "weekly"), required=True)
    job_run.add_argument("--week")
    job_run.add_argument("--as-of")
    job_run.add_argument("--format", choices=("json", "markdown"), default="json")
    job_run.add_argument("--require-git", action="store_true")
    job_run.add_argument("--backfill-weeks", type=int, default=1)
    review = commands.add_parser("review").add_subparsers(dest="review_action", required=True)
    for action in ("principal", "list", "prepare", "approve", "revoke", "batch-review", "evo-list", "evo-approve", "evo-reject", "evo-publish", "evo-rollback"):
        operation = review.add_parser(action)
        operation.add_argument("--config", required=True)
        if action == "prepare":
            operation.add_argument("--draft", required=True)
            operation.add_argument("--target", required=True)
            operation.add_argument("--asset-id")
            operation.add_argument("--expected-revision", required=True, type=int)
            operation.add_argument("--expected-checksum")
        elif action == "approve":
            operation.add_argument("--candidate-id", required=True)
            operation.add_argument("--candidate-sha", required=True)
        elif action == "revoke":
            operation.add_argument("--id", required=True)
            operation.add_argument("--expected-revision", required=True, type=int)
            operation.add_argument("--delete", action="store_true")
        elif action == "batch-review":
            operation.add_argument("--approve", action="append", default=[])
            operation.add_argument("--reject", action="append", default=[])
            operation.add_argument("--dry-run", action="store_true")
            operation.add_argument("--interactive", "-i", action="store_true")
            operation.add_argument("--no-color", action="store_true")
        elif action == "evo-list":
            operation.add_argument("--week")
            operation.add_argument("--status")
        elif action in ("evo-approve", "evo-reject"):
            operation.add_argument("--candidate-id", required=True)
            operation.add_argument("--reason")
        elif action == "evo-publish":
            operation.add_argument("--candidate-id", required=True)
            operation.add_argument("--candidate-root", required=True)
            operation.add_argument("--expected-baseline-snapshot")
            operation.add_argument("--expected-candidate-sha256")
            operation.add_argument("--idempotency-key")
        elif action == "evo-rollback":
            operation.add_argument("--anchor-id", required=True)
            operation.add_argument("--idempotency-key")
    try:
        args = parser.parse_args(argv)
        if args.command == "doctor":
            deployment = load_deployment(args.config)
            data = {"valid": True, "composer_mode": deployment.composer_mode,
                    "model_provider_count": len(deployment.allowed_model_providers)}
        elif args.command == "status":
            from .workspace_status import workspace_status
            data = workspace_status(Path(args.config))
        elif args.command == "overview":
            from .workspace_status import render_workspace_overview
            data = render_workspace_overview(
                Path(args.config),
                output_path=Path(args.out) if args.out else None,
            )
        elif args.command == "init":
            from .personal_workspace import init_personal_workspace
            data = init_personal_workspace(
                Path(args.dir),
                domain_id=args.domain,
                harness=args.harness,
                governance_mode=args.governance_mode,
            )
        elif args.command == "restore":
            from .external_skills import restore_personal_workspace
            data = restore_personal_workspace(
                Path(args.config),
                harness=args.harness,
                governance_mode=args.governance_mode,
            )
        elif args.command == "harness":
            from .harness_config import check_harness_config, install_harness_config
            if args.harness_action == "check":
                data = check_harness_config(
                    Path(args.config),
                    Path(args.target),
                    harness=args.harness,
                )
            else:
                data = install_harness_config(
                    Path(args.config),
                    Path(args.target),
                    harness=args.harness,
                    governance_mode=args.governance_mode,
                    apply=bool(args.apply),
                    backup=not bool(args.no_backup),
                )
        elif args.command == "skill":
            from .external_skills import list_external_skills, register_external_skill
            from .skill_incubator import propose_personal_skill, suggest_skill_candidates
            deployment = load_deployment(args.config)
            if args.skill_action == "candidates":
                data = suggest_skill_candidates(
                    deployment.knowledge_root,
                    deployment.runtime_root,
                    deployment.domain_id,
                    min_occurrences=args.min_count,
                )
            elif args.skill_action == "list":
                data = {"skills": list_external_skills(deployment.capability_root)}
            elif args.skill_action == "register":
                data = register_external_skill(
                    deployment.capability_root,
                    skill_id=args.id,
                    mode=args.mode,
                    source_url=args.source_url,
                    pinned_ref=args.ref,
                    license_id=args.license,
                    local_source=Path(args.local_source) if args.local_source else None,
                    expected_sha256=args.sha256,
                )
            else:
                data = propose_personal_skill(
                    deployment.capability_root,
                    skill_id=args.id,
                    title=args.title,
                    when_to_use=args.when,
                    steps=args.step,
                    verification=args.verify,
                    rollback=args.rollback,
                    source_refs=args.source,
                    forbidden=args.forbidden,
                    criteria=dict(
                        repeated_3x=bool(args.repeated_3x),
                        strong_personal_preference=bool(args.strong_preference),
                        cross_project_reuse=bool(args.cross_project),
                        verifiable_dod=bool(args.verifiable_dod),
                    ),
                )
        elif args.command == "kb":
            data = {"valid": True, "count": len(validate_knowledge_files(args.file))}
        elif args.command == "report":
            from .observatory.store import EventStore
            from .observatory.report import build_report, markdown_report
            from .observatory.ui import build_ui_model, render_observatory_html
            deployment = load_deployment(args.config)
            store = EventStore(deployment.runtime_root, deployment.domain_id)
            if args.format == "html":
                ui_model = build_ui_model(store, deployment.domain_id, period=args.period, day=args.date)
                if hasattr(sys.stdout, "reconfigure"):
                    sys.stdout.reconfigure(encoding="utf-8")
                print(render_observatory_html(ui_model))
                return 0
            data = build_report(store, period=args.period, day=args.date)
            if args.format == "markdown":
                if hasattr(sys.stdout, "reconfigure"):
                    sys.stdout.reconfigure(encoding="utf-8")
                print(markdown_report(data))
                return 0
        elif args.command == "job":
            deployment = load_deployment(args.config)
            as_of = parse_cli_as_of(args.as_of)
            markdown_text = None
            if args.kind == "lineage":
                from .lineage.analyzer import markdown_lineage_report, run_weekly_lineage
                data = run_weekly_lineage(
                    deployment.knowledge_root,
                    deployment.capability_root,
                    deployment.runtime_root,
                    deployment.domain_id,
                    schedule_bucket=args.week,
                    as_of=as_of,
                    require_git=args.require_git,
                )
                markdown_text = markdown_lineage_report(data) if args.format == "markdown" else None
            elif args.kind == "evolution":
                from .evolution.engine import markdown_evolution_report, run_weekly_evolution
                data = run_weekly_evolution(
                    deployment.capability_root,
                    deployment.runtime_root,
                    deployment.domain_id,
                    knowledge_root=deployment.knowledge_root,
                    schedule_bucket=args.week,
                    as_of=as_of,
                    require_git=args.require_git,
                )
                markdown_text = markdown_evolution_report(data) if args.format == "markdown" else None
            elif args.kind == "wiki":
                from .scheduler.wiki_maintenance import markdown_wiki_report, run_weekly_wiki_maintenance
                data = run_weekly_wiki_maintenance(
                    deployment.knowledge_root,
                    deployment.runtime_root,
                    deployment.domain_id,
                    schedule_bucket=args.week,
                    as_of=as_of,
                    require_git=args.require_git,
                )
                markdown_text = markdown_wiki_report(data) if args.format == "markdown" else None
            else:
                from .scheduler.runner import run_weekly_governance
                data = run_weekly_governance(
                    deployment.knowledge_root,
                    deployment.capability_root,
                    deployment.runtime_root,
                    deployment.domain_id,
                    schedule_bucket=args.week,
                    backfill_weeks=args.backfill_weeks,
                    as_of=as_of,
                    require_git=args.require_git,
                )
            if markdown_text is not None:
                if hasattr(sys.stdout, "reconfigure"):
                    sys.stdout.reconfigure(encoding="utf-8")
                print(markdown_text)
                return 0
        else:
            if not sys.flags.isolated:
                raise KCEError("FORBIDDEN", "审核操作必须通过 python -I 的受信 reviewer 启动器运行")
            from .publication.authority import PublicationAuthority
            from .publication.identity import current_principal
            deployment = load_deployment(args.config)
            if args.review_action == "principal":
                data = {"principal": current_principal(deployment.domain_id)}
            elif args.review_action.startswith("evo-"):
                from .evolution import EvolutionStore, publish_candidate, review_candidate, rollback_capability
                if args.review_action == "evo-list":
                    db_path = deployment.runtime_root / "evolution.sqlite3"
                    if not db_path.exists():
                        data = {"domain_id": deployment.domain_id, "candidates": []}
                    else:
                        store = EvolutionStore(deployment.runtime_root, deployment.domain_id, create=False)
                        data = {"domain_id": deployment.domain_id, "candidates": store.list_candidates(schedule_bucket=args.week, status=args.status)}
                elif args.review_action in ("evo-approve", "evo-reject"):
                    data = review_candidate(
                        deployment.runtime_root,
                        deployment.domain_id,
                        candidate_id=args.candidate_id,
                        decision="approve" if args.review_action == "evo-approve" else "reject",
                        capability_root=deployment.capability_root,
                        knowledge_root=deployment.knowledge_root,
                        reason=args.reason,
                    )
                elif args.review_action == "evo-publish":
                    cand_root = Path(args.candidate_root)
                    if not cand_root.is_absolute():
                        raise KCEError("FORBIDDEN", "候选目录必须为受信绝对路径")
                    data = publish_candidate(
                        deployment.runtime_root,
                        deployment.domain_id,
                        candidate_id=args.candidate_id,
                        capability_root=deployment.capability_root,
                        candidate_root=cand_root,
                        knowledge_root=deployment.knowledge_root,
                        expected_baseline_snapshot=args.expected_baseline_snapshot,
                        expected_candidate_sha256=args.expected_candidate_sha256,
                        idempotency_key=args.idempotency_key,
                    )
                else:
                    data = rollback_capability(
                        deployment.runtime_root,
                        deployment.domain_id,
                        anchor_deployment_id=args.anchor_id,
                        capability_root=deployment.capability_root,
                        knowledge_root=deployment.knowledge_root,
                        idempotency_key=args.idempotency_key,
                    )
            else:
                authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)
                if args.review_action == "list":
                    data = {"records": authority.status()}
                elif args.review_action == "revoke":
                    data = authority.revoke(args.id, expected_revision=args.expected_revision, delete=args.delete)
                elif args.review_action == "batch-review":
                    from .personal_governance import interactive_review_drafts, review_draft_batch, scan_pending_drafts
                    if args.interactive:
                        if args.dry_run or args.approve or args.reject:
                            raise KCEError("INVALID_ARGUMENT", "--interactive 不能与 --dry-run/--approve/--reject 同时使用")
                        from .adapters.basic_memory_cli import BasicMemoryCLI
                        from .derived_fts import DerivedFTSIndex
                        backend = BasicMemoryCLI(deployment.knowledge_root, deployment.runtime_root / "publication-bm")
                        fts_path = deployment.runtime_root / "derived_fts.sqlite3"
                        fts = DerivedFTSIndex(fts_path, deployment.domain_id) if fts_path.is_file() else None
                        data = asyncio.run(interactive_review_drafts(
                            authority,
                            backend=backend,
                            indexer=backend.index,
                            normalizer=backend.normalize,
                            derived_fts=fts,
                            color=not args.no_color,
                        ))
                    elif args.dry_run or (not args.approve and not args.reject):
                        data = {"pending": scan_pending_drafts(deployment.knowledge_root, authority, include_diff=True)}
                    else:
                        from .adapters.basic_memory_cli import BasicMemoryCLI
                        from .derived_fts import DerivedFTSIndex
                        backend = BasicMemoryCLI(deployment.knowledge_root, deployment.runtime_root / "publication-bm")
                        decisions = {rel: "approve" for rel in args.approve} | {rel: "reject" for rel in args.reject}
                        fts_path = deployment.runtime_root / "derived_fts.sqlite3"
                        fts = DerivedFTSIndex(fts_path, deployment.domain_id) if fts_path.is_file() else None
                        data = asyncio.run(review_draft_batch(
                            authority, decisions=decisions, backend=backend,
                            indexer=backend.index, normalizer=backend.normalize, derived_fts=fts,
                        ))
                else:
                    from .adapters.basic_memory_cli import BasicMemoryCLI
                    backend = BasicMemoryCLI(deployment.knowledge_root, deployment.runtime_root / "publication-bm")
                    if args.review_action == "prepare":
                        data = authority.prepare(args.draft, args.target, normalizer=backend.normalize,
                            asset_id=args.asset_id, expected_revision=args.expected_revision, expected_checksum=args.expected_checksum)
                    else:
                        data = asyncio.run(authority.approve(args.candidate_id, args.candidate_sha, indexer=backend.index, backend=backend))
        response = dict(request_id=request_id, ok=True, data=data, warnings=[], partial=False)
        exit_code = 0
    except KCEError as error:
        response = dict(request_id=request_id, ok=False,
                        error=dict(code=error.code, message=str(error), retryable=error.code == "UNAVAILABLE"), warnings=[])
        exit_code = error.exit_code
    print(json.dumps(response, ensure_ascii=True))
    return exit_code
