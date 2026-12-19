"""KCE-017：单域 SQLite WAL 调度与 Wiki 维护派生存储 + 原子目录作业锁。"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3

from .._job_utils import checked_dir, checked_subpath
from ..errors import KCEError
from .._compat import resource_path

APP_ID = 0x4B434553  # "KCES"
SCHEMA_VERSION = 1
MIGRATION = resource_path("migrations/004_scheduler.sql")
LOCK_KIND_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@contextmanager
def acquire_job_lock(runtime_root: Path, domain_id: str, job_kind: str):
    """同域同作业原子目录锁：并发占用立即返回 CONFLICT，不静默抢占或覆盖活动锁。"""
    if not isinstance(job_kind, str) or not LOCK_KIND_PATTERN.fullmatch(job_kind):
        raise KCEError("INVALID_ARGUMENT", "作业锁标识无效")
    r_root = checked_dir(runtime_root, "运行")
    locks_dir = checked_subpath(r_root, ".job-locks", "作业锁目录不允许链接")
    locks_dir.mkdir(parents=True, exist_ok=True)
    lock_dir = checked_subpath(r_root, f".job-locks/{job_kind}.lock", "作业锁不允许链接")
    try:
        os.mkdir(lock_dir)
    except FileExistsError:
        raise KCEError("CONFLICT", f"作业 {job_kind} 正在执行或存在未清理锁，拒绝并发/重复执行") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "无法创建作业锁") from None
    meta_file = lock_dir / "owner.json"
    try:
        meta_file.write_text(
            json.dumps(
                dict(
                    domain_id=domain_id,
                    job_kind=job_kind,
                    pid=os.getpid(),
                    acquired_at=datetime.now(timezone.utc).isoformat(),
                ),
                ensure_ascii=True,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        yield lock_dir
    finally:
        try:
            meta_file.unlink(missing_ok=True)
            lock_dir.rmdir()
        except OSError:
            pass


class SchedulerStore:
    """本域 runtime_root/scheduler.sqlite3 独立 WAL 存储。"""

    def __init__(self, runtime_root: Path, domain_id: str, *, create: bool = False):
        if not isinstance(domain_id, str) or not domain_id.strip():
            raise KCEError("INVALID_ARGUMENT", "domain_id 无效")
        self.runtime_root = checked_dir(runtime_root, "运行")
        self.domain_id = domain_id
        self.path = checked_subpath(self.runtime_root, "scheduler.sqlite3", "调度库路径不允许链接")
        self._init_db(create=create)

    def _connect(self, *, create: bool) -> sqlite3.Connection:
        if not create and not self.path.exists():
            raise KCEError("UNAVAILABLE", "调度库不存在")
        try:
            conn = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "调度库不可用") from None

    def _init_db(self, *, create: bool):
        with closing(self._connect(create=create)) as conn:
            try:
                app_id = conn.execute("PRAGMA application_id").fetchone()[0]
                user_ver = conn.execute("PRAGMA user_version").fetchone()[0]
                has_tables = bool(
                    conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='deployment'").fetchone()
                )
                if not has_tables:
                    if not create:
                        raise KCEError("UNAVAILABLE", "调度库未初始化")
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute(f"PRAGMA application_id={APP_ID}")
                    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    conn.executescript(MIGRATION.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO deployment(singleton, domain_id) VALUES (1, ?)", (self.domain_id,))
                else:
                    if app_id != APP_ID:
                        raise KCEError("UNSUPPORTED", "调度库标识不匹配")
                    if user_ver != SCHEMA_VERSION:
                        raise KCEError("UNSUPPORTED", "不支持的调度库版本")
                    row = conn.execute("SELECT domain_id FROM deployment WHERE singleton=1").fetchone()
                    if row is None or row["domain_id"] != self.domain_id:
                        raise KCEError("FORBIDDEN", "调度库不属于当前域")
            except KCEError:
                raise
            except sqlite3.Error:
                raise KCEError("UNAVAILABLE", "调度库损坏或不可用") from None

    def find_completed_wiki_run(self, job_kind: str, input_hash: str, schedule_bucket: str) -> dict | None:
        with closing(self._connect(create=False)) as conn:
            row = conn.execute(
                """
                SELECT job_id, output_ref, output_sha256, result_json
                FROM wiki_job_runs
                WHERE job_kind=? AND input_hash=? AND schedule_bucket=? AND status='completed'
                """,
                (job_kind, input_hash, schedule_bucket),
            ).fetchone()
            if row is None:
                return None
            return dict(
                job_id=row["job_id"],
                output_ref=row["output_ref"],
                output_sha256=row["output_sha256"],
                result=json.loads(row["result_json"]),
            )

    def save_wiki_run(self, record: dict, candidates: list[dict]) -> None:
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    INSERT INTO wiki_job_runs(
                        job_id, job_kind, schedule_bucket, input_hash,
                        knowledge_head, knowledge_snapshot_sha256,
                        status, started_at, finished_at,
                        output_ref, output_sha256, result_json, error_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record["job_id"],
                        record["job_kind"],
                        record["schedule_bucket"],
                        record["input_hash"],
                        record["knowledge_head"],
                        record["knowledge_snapshot_sha256"],
                        record["status"],
                        record["started_at"],
                        record["finished_at"],
                        record["output_ref"],
                        record["output_sha256"],
                        json.dumps(record["result"], ensure_ascii=True, sort_keys=True),
                        record.get("error_code"),
                    ),
                )
                for cand in candidates:
                    conn.execute(
                        """
                        INSERT INTO wiki_candidates(
                            candidate_key, first_job_id, last_job_id, schedule_bucket,
                            note_id, reason, severity, details_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(candidate_key) DO UPDATE SET
                            last_job_id=excluded.last_job_id,
                            details_json=excluded.details_json
                        """,
                        (
                            cand["candidate_key"],
                            record["job_id"],
                            record["job_id"],
                            record["schedule_bucket"],
                            cand["note_id"],
                            cand["reason"],
                            cand["severity"],
                            json.dumps(cand, ensure_ascii=True, sort_keys=True),
                        ),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def record_schedule_run(self, record: dict) -> None:
        with closing(self._connect(create=False)) as conn:
            conn.execute(
                """
                INSERT INTO schedule_runs(
                    run_id, job_kind, schedule_bucket, status, attempts,
                    error_code, work_ref, started_at, finished_at, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["run_id"],
                    record["job_kind"],
                    record["schedule_bucket"],
                    record["status"],
                    record["attempts"],
                    record.get("error_code"),
                    record.get("work_ref"),
                    record["started_at"],
                    record["finished_at"],
                    json.dumps(record.get("summary", {}), ensure_ascii=True, sort_keys=True),
                ),
            )
