"""只读 CLI；返回校验状态或聚合指标，不输出知识正文或完整配置。"""
import argparse
import asyncio
import json
import sys
from uuid import uuid4

from .deployment import load_deployment
from .errors import KCEError
from .validation import validate_knowledge_files


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise KCEError("INVALID_ARGUMENT", "命令或参数无效")


def main(argv=None) -> int:
    request_id = "req-" + uuid4().hex
    parser = Parser(prog="kce")
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--config", required=True)
    kb = commands.add_parser("kb").add_subparsers(dest="action", required=True)
    kb.add_parser("validate").add_argument("--file", action="append", required=True)
    report = commands.add_parser("report")
    report.add_argument("--config", required=True)
    report.add_argument("--period", choices=("day", "week"), default="day")
    report.add_argument("--date")
    report.add_argument("--format", choices=("json", "markdown"), default="json")
    job = commands.add_parser("job").add_subparsers(dest="job_action", required=True)
    job_run = job.add_parser("run")
    job_run.add_argument("--config", required=True)
    job_run.add_argument("--kind", choices=("lineage", "evolution", "wiki"), required=True)
    job_run.add_argument("--week")
    job_run.add_argument("--as-of")
    job_run.add_argument("--format", choices=("json", "markdown"), default="json")
    job_run.add_argument("--require-git", action="store_true")
    review = commands.add_parser("review").add_subparsers(dest="review_action", required=True)
    for action in ("principal", "list", "prepare", "approve", "revoke"):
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
    try:
        args = parser.parse_args(argv)
        if args.command == "doctor":
            deployment = load_deployment(args.config)
            data = {"valid": True, "composer_mode": deployment.composer_mode,
                    "model_provider_count": len(deployment.allowed_model_providers)}
        elif args.command == "kb":
            data = {"valid": True, "count": len(validate_knowledge_files(args.file))}
        elif args.command == "report":
            from .observatory.store import EventStore
            from .observatory.report import build_report, markdown_report
            deployment = load_deployment(args.config)
            data = build_report(EventStore(deployment.runtime_root, deployment.domain_id), period=args.period, day=args.date)
            if args.format == "markdown":
                if hasattr(sys.stdout, "reconfigure"):
                    sys.stdout.reconfigure(encoding="utf-8")
                print(markdown_report(data))
                return 0
        elif args.command == "job":
            if args.kind != "lineage":
                raise KCEError("UNSUPPORTED", "当前仅支持 lineage 周治理任务")
            from datetime import date, datetime, timezone
            from .lineage.analyzer import markdown_lineage_report, run_weekly_lineage
            deployment = load_deployment(args.config)
            as_of = None
            if args.as_of is not None:
                try:
                    if len(args.as_of) == 10:
                        parsed_date = date.fromisoformat(args.as_of)
                        as_of = datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
                    else:
                        as_of = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
                        if as_of.tzinfo is None:
                            raise ValueError()
                except ValueError:
                    raise KCEError("INVALID_ARGUMENT", "任务基准时间无效") from None
            data = run_weekly_lineage(
                deployment.knowledge_root,
                deployment.capability_root,
                deployment.runtime_root,
                deployment.domain_id,
                schedule_bucket=args.week,
                as_of=as_of,
                require_git=args.require_git,
            )
            if args.format == "markdown":
                if hasattr(sys.stdout, "reconfigure"):
                    sys.stdout.reconfigure(encoding="utf-8")
                print(markdown_lineage_report(data))
                return 0
        else:
            if not sys.flags.isolated:
                raise KCEError("FORBIDDEN", "审核操作必须通过 python -I 的受信 reviewer 启动器运行")
            from .publication.authority import PublicationAuthority
            from .publication.identity import current_principal
            deployment = load_deployment(args.config)
            if args.review_action == "principal":
                data = {"principal": current_principal(deployment.domain_id)}
            else:
                authority = PublicationAuthority(deployment.knowledge_root, deployment.domain_id)
                if args.review_action == "list":
                    data = {"records": authority.status()}
                elif args.review_action == "revoke":
                    data = authority.revoke(args.id, expected_revision=args.expected_revision, delete=args.delete)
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
