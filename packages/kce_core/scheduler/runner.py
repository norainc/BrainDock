"""KCE-017：受控周治理调度入口（有限指数退避重试、离线补跑、不建第二任务引擎）。"""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import time
from uuid import uuid4

from .._job_utils import parse_as_of_and_week, validate_independent_roots
from ..adapters.awr import AWRAdapter
from ..errors import KCEError
from ..evolution.engine import run_weekly_evolution
from ..lineage.analyzer import run_weekly_lineage
from .store import SchedulerStore, acquire_job_lock
from .wiki_maintenance import run_weekly_wiki_maintenance

RETRYABLE_CODES = frozenset({"UNAVAILABLE"})


def run_scheduled_job(
    *,
    job_kind: str,
    knowledge_root: Path,
    capability_root: Path,
    runtime_root: Path,
    domain_id: str,
    schedule_bucket: str | None = None,
    as_of: datetime | date | None = None,
    require_git: bool = False,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
    sleep_fn=time.sleep,
    work_ref: str | None = None,
    job_callable=None,
) -> dict:
    """以固定重试预算（默认 3 次、仅 UNAVAILABLE 指数退避）执行单个周治理任务并记录运行摘要。"""
    if job_kind not in {"lineage", "evolution", "wiki"}:
        raise KCEError("INVALID_ARGUMENT", "不支持的调度作业类型")
    if type(max_retries) is not int or not 1 <= max_retries <= 3:
        raise KCEError("INVALID_ARGUMENT", "max_retries 必须在 1 到 3 之间")
    if type(base_backoff_seconds) not in (int, float) or not 0.0 <= base_backoff_seconds <= 60.0:
        raise KCEError("INVALID_ARGUMENT", "base_backoff_seconds 无效")

    k_root, c_root, r_root = validate_independent_roots(
        [("知识", knowledge_root), ("能力", capability_root), ("运行", runtime_root)],
        message="知识、能力与运行目录必须独立",
    )
    as_of_date, bucket = parse_as_of_and_week(as_of, schedule_bucket)
    store = SchedulerStore(r_root, domain_id, create=True)
    started_at = datetime.now(timezone.utc).isoformat()
    run_id = "sched-" + uuid4().hex

    def _invoke():
        if job_callable is not None:
            return job_callable()
        if job_kind == "lineage":
            return run_weekly_lineage(
                k_root, c_root, r_root, domain_id,
                schedule_bucket=bucket, as_of=as_of_date, require_git=require_git,
            )
        if job_kind == "evolution":
            return run_weekly_evolution(
                c_root, r_root, domain_id,
                knowledge_root=k_root, schedule_bucket=bucket, as_of=as_of_date, require_git=require_git,
            )
        return run_weekly_wiki_maintenance(
            k_root, r_root, domain_id,
            schedule_bucket=bucket, as_of=as_of_date, require_git=require_git,
        )

    attempts = 0
    last_error: KCEError | None = None
    while attempts < max_retries:
        attempts += 1
        try:
            res = _invoke()
            store.record_schedule_run(
                dict(
                    run_id=run_id,
                    job_kind=job_kind,
                    schedule_bucket=bucket,
                    status="completed",
                    attempts=attempts,
                    error_code=None,
                    work_ref=work_ref,
                    started_at=started_at,
                    finished_at=datetime.now(timezone.utc).isoformat(),
                    summary=dict(
                        job_id=res.get("job_id") if isinstance(res, dict) else None,
                        idempotent_reused=bool(res.get("idempotent_reused")) if isinstance(res, dict) else False,
                        report_path=res.get("report_path") if isinstance(res, dict) else None,
                    ),
                )
            )
            return dict(
                run_id=run_id,
                job_kind=job_kind,
                schedule_bucket=bucket,
                status="completed",
                attempts=attempts,
                work_ref=work_ref,
                result=res,
            )
        except KCEError as error:
            last_error = error
            if error.code not in RETRYABLE_CODES or attempts >= max_retries:
                break
            sleep_fn(float(base_backoff_seconds) * (2 ** (attempts - 1)))

    assert last_error is not None
    store.record_schedule_run(
        dict(
            run_id=run_id,
            job_kind=job_kind,
            schedule_bucket=bucket,
            status="failed",
            attempts=attempts,
            error_code=last_error.code,
            work_ref=work_ref,
            started_at=started_at,
            finished_at=datetime.now(timezone.utc).isoformat(),
            summary=dict(error_code=last_error.code),
        )
    )
    raise last_error


def _recent_week_buckets(as_of_date: date, count: int) -> list[str]:
    buckets: list[str] = []
    for offset in range(count - 1, -1, -1):
        d = as_of_date - timedelta(days=7 * offset)
        iso = d.isocalendar()
        b = f"{iso.year:04d}-W{iso.week:02d}"
        if b not in buckets:
            buckets.append(b)
    return buckets


def run_weekly_governance(
    knowledge_root: Path,
    capability_root: Path,
    runtime_root: Path,
    domain_id: str,
    *,
    schedule_bucket: str | None = None,
    schedule_buckets: list[str] | None = None,
    backfill_weeks: int = 1,
    as_of: datetime | date | None = None,
    require_git: bool = False,
    max_retries: int = 3,
    base_backoff_seconds: float = 1.0,
    sleep_fn=time.sleep,
    awr_adapter: AWRAdapter | None = None,
) -> dict:
    """编排同域每周 Lineage/Evolution/Wiki 治理（支持离线补跑与可选 AWR 只读降级），不自动批准发布。"""
    k_root, c_root, r_root = validate_independent_roots(
        [("知识", knowledge_root), ("能力", capability_root), ("运行", runtime_root)],
        message="知识、能力与运行目录必须独立",
    )
    as_of_dt, default_bucket = parse_as_of_and_week(as_of, schedule_bucket)
    as_of_date = as_of_dt.date()
    if schedule_buckets is not None:
        if not isinstance(schedule_buckets, list) or not 1 <= len(schedule_buckets) <= 12:
            raise KCEError("INVALID_ARGUMENT", "schedule_buckets 必须为 1 到 12 个有效周期")
        buckets = [parse_as_of_and_week(as_of_dt, b)[1] for b in schedule_buckets]
    else:
        if type(backfill_weeks) is not int or not 1 <= backfill_weeks <= 12:
            raise KCEError("INVALID_ARGUMENT", "backfill_weeks 必须在 1 到 12 之间")
        buckets = [default_bucket] if backfill_weeks == 1 else _recent_week_buckets(as_of_date, backfill_weeks)

    awr_info = (
        awr_adapter.read_opaque_work_ref()
        if awr_adapter is not None
        else dict(awr_status="disabled", work_ref=None, work_state="not_managed_by_kce")
    )

    with acquire_job_lock(r_root, domain_id, "weekly_governance"):
        bucket_results: list[dict] = []
        for bucket in buckets:
            jobs = {}
            for kind in ("lineage", "evolution", "wiki"):
                run_rec = run_scheduled_job(
                    job_kind=kind,
                    knowledge_root=k_root,
                    capability_root=c_root,
                    runtime_root=r_root,
                    domain_id=domain_id,
                    schedule_bucket=bucket,
                    as_of=as_of_dt,
                    require_git=require_git,
                    max_retries=max_retries,
                    base_backoff_seconds=base_backoff_seconds,
                    sleep_fn=sleep_fn,
                    work_ref=awr_info["work_ref"],
                )
                jobs[kind] = run_rec["result"]
            bucket_results.append(dict(schedule_bucket=bucket, jobs=jobs))

    return dict(
        domain_id=domain_id,
        status="completed",
        as_of=as_of_date.isoformat(),
        auto_published=False,
        awr_status=awr_info["awr_status"],
        work_ref=awr_info["work_ref"],
        work_state="not_managed_by_kce",
        buckets=bucket_results,
    )
