"""固定 runtime 下的单域 SQLite Skill Evolution 存储；不保存敏感正文。"""
import hashlib
import json
from pathlib import Path

from .._job_utils import DomainSQLiteStore
from ..errors import KCEError
from .._compat import resource_path


def candidate_key(
    domain_id: str,
    schedule_bucket: str,
    *,
    capability_id: str,
    baseline_version: str,
    proposed_version: str,
    change_kind: str,
    diff_sha256: str,
) -> str:
    """生成用于周任务幂等去重的稳定候选版本键。"""
    payload = [
        domain_id,
        schedule_bucket,
        capability_id,
        baseline_version,
        proposed_version,
        change_kind,
        diff_sha256,
    ]
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return "cand-" + hashlib.sha256(raw).hexdigest()[:32]


class EvolutionStore(DomainSQLiteStore):
    """单域 Skill Evolution 周报、候选版本、Eval 与部署锚点存储。"""

    DB_NAME = "evolution.sqlite3"
    APP_ID = 0x4B434545
    MIGRATION = resource_path("migrations/003_evolution.sql")
    LABEL = "演进"

    def find_completed_job(self, job_kind: str, input_hash: str, schedule_bucket: str) -> dict | None:
        with self._connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT job_id, output_ref, output_sha256, result_json FROM job_runs "
                "WHERE job_kind=? AND input_hash=? AND schedule_bucket=? AND status='completed'",
                (job_kind, input_hash, schedule_bucket),
            ).fetchone()
            if row is None:
                return None
            total_bucket = conn.execute(
                "SELECT count(*) FROM evolution_candidates WHERE schedule_bucket=?",
                (schedule_bucket,),
            ).fetchone()[0]
        return dict(
            job_id=row[0],
            output_ref=row[1],
            output_sha256=row[2],
            result=json.loads(row[3]),
            total_candidates_count=total_bucket,
        )

    def latest_completed_job(self, job_kind: str = "evolution_weekly", *, max_bucket: str | None = None) -> dict | None:
        with self._connect(readonly=True) as conn:
            if max_bucket is not None:
                row = conn.execute(
                    "SELECT job_id, schedule_bucket, input_hash, capability_head, knowledge_head, "
                    "capability_snapshot_sha256, knowledge_snapshot_sha256, observatory_fingerprint, "
                    "output_ref, output_sha256, result_json "
                    "FROM job_runs WHERE job_kind=? AND status='completed' AND schedule_bucket <= ? "
                    "ORDER BY schedule_bucket DESC, rowid DESC LIMIT 1",
                    (job_kind, max_bucket),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT job_id, schedule_bucket, input_hash, capability_head, knowledge_head, "
                    "capability_snapshot_sha256, knowledge_snapshot_sha256, observatory_fingerprint, "
                    "output_ref, output_sha256, result_json "
                    "FROM job_runs WHERE job_kind=? AND status='completed' ORDER BY rowid DESC LIMIT 1",
                    (job_kind,),
                ).fetchone()
            if row is None:
                return None
        return dict(
            job_id=row[0],
            schedule_bucket=row[1],
            input_hash=row[2],
            capability_head=row[3],
            knowledge_head=row[4],
            capability_snapshot_sha256=row[5],
            knowledge_snapshot_sha256=row[6],
            observatory_fingerprint=row[7],
            output_ref=row[8],
            output_sha256=row[9],
            result=json.loads(row[10]),
        )

    def bucket_output_hashes(self, schedule_bucket: str) -> set[str]:
        with self._connect(readonly=True) as conn:
            rows = conn.execute(
                "SELECT output_sha256 FROM job_runs WHERE schedule_bucket=? AND status='completed'",
                (schedule_bucket,),
            ).fetchall()
        return {row[0] for row in rows}

    def persist_completed_job(
        self,
        *,
        job_id: str,
        job_kind: str,
        schedule_bucket: str,
        input_hash: str,
        capability_head: str | None,
        knowledge_head: str | None,
        capability_snapshot_sha256: str,
        knowledge_snapshot_sha256: str | None,
        observatory_fingerprint: str,
        started_at: str,
        finished_at: str,
        output_ref: str,
        output_sha256: str,
        result: dict,
        groups: list[dict],
        candidates: list[dict],
        before_commit=None,
    ) -> tuple[dict, bool, int, int]:
        """原子持久化演进周报与候选记录；同键已存在时幂等复用。"""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT job_id, output_ref, output_sha256, result_json FROM job_runs "
                "WHERE job_kind=? AND input_hash=? AND schedule_bucket=? AND status='completed'",
                (job_kind, input_hash, schedule_bucket),
            ).fetchone()
            if existing is not None:
                total_bucket = conn.execute(
                    "SELECT count(*) FROM evolution_candidates WHERE schedule_bucket=?",
                    (schedule_bucket,),
                ).fetchone()[0]
                return json.loads(existing[3]), True, 0, total_bucket

            conn.execute(
                "INSERT INTO job_runs(job_id, job_kind, schedule_bucket, input_hash, capability_head, "
                "knowledge_head, capability_snapshot_sha256, knowledge_snapshot_sha256, observatory_fingerprint, "
                "status, started_at, finished_at, output_ref, output_sha256, result_json, error_code) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, ?, ?, ?, NULL)",
                (
                    job_id,
                    job_kind,
                    schedule_bucket,
                    input_hash,
                    capability_head,
                    knowledge_head,
                    capability_snapshot_sha256,
                    knowledge_snapshot_sha256,
                    observatory_fingerprint,
                    started_at,
                    finished_at,
                    output_ref,
                    output_sha256,
                    json.dumps(result, ensure_ascii=False, sort_keys=True),
                ),
            )

            conn.executemany(
                "INSERT INTO evolution_groups(job_id, capability_id, version, harness, task_type, "
                "total_requests, valid_sample_count, observation_only, tool_invoked_count, "
                "tool_completed_count, tool_completed_ok_count, tool_execution_success_rate, "
                "task_evaluated_count, task_ok_count, task_failed_count, task_conflicting_count, "
                "task_unknown_count, task_self_report_count, task_success_rate, tokens_in_median, "
                "tokens_in_p95, tokens_known_samples, tool_calls_median, tool_calls_known_samples, "
                "latency_ms_median, latency_ms_p95, latency_known_samples, metrics_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        job_id,
                        grp["capability_id"],
                        grp["version"],
                        grp["harness"],
                        grp["task_type"],
                        grp["total_requests"],
                        grp["valid_sample_count"],
                        1 if grp["observation_only"] else 0,
                        grp["tool_execution"]["invoked_count"],
                        grp["tool_execution"]["completed_count"],
                        grp["tool_execution"]["completed_ok_count"],
                        grp["tool_execution"]["success_rate"],
                        grp["task_evaluation"]["evaluated_count"],
                        grp["task_evaluation"]["ok_count"],
                        grp["task_evaluation"]["failed_count"],
                        grp["task_evaluation"]["conflicting_count"],
                        grp["task_evaluation"]["unknown_count"],
                        grp["task_evaluation"]["self_report_count"],
                        grp["task_evaluation"]["success_rate"],
                        grp["tokens_in"]["median"],
                        grp["tokens_in"]["p95"],
                        grp["tokens_in"]["known_samples"],
                        grp["tool_calls"]["median"],
                        grp["tool_calls"]["known_samples"],
                        grp["latency_ms"]["median"],
                        grp["latency_ms"]["p95"],
                        grp["latency_ms"]["known_samples"],
                        json.dumps(grp, ensure_ascii=False, sort_keys=True),
                    )
                    for grp in groups
                ],
            )

            new_count = 0
            stored_candidates = []
            for cand in candidates:
                diff_sha = hashlib.sha256(
                    json.dumps(cand["diff"], ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                key = candidate_key(
                    self.domain_id,
                    schedule_bucket,
                    capability_id=cand["capability_id"],
                    baseline_version=cand["baseline_version"],
                    proposed_version=cand["proposed_version"],
                    change_kind=cand["change_kind"],
                    diff_sha256=diff_sha,
                )
                cid = cand.get("candidate_id") or key
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO evolution_candidates(candidate_id, candidate_key, first_job_id, "
                    "last_job_id, schedule_bucket, input_hash, capability_id, baseline_version, proposed_version, "
                    "change_kind, risk_level, status, deterministic_eval_status, model_eval_status, "
                    "approval_state, reviewer_ref, reviewed_at, permissions_changed, rationale, diff_json, "
                    "expected_impact_json, rollback_plan_json, details_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', 'not_run', 'not_tested', "
                    "'pending_review', NULL, NULL, ?, ?, ?, ?, ?, ?)",
                    (
                        cid,
                        key,
                        job_id,
                        job_id,
                        schedule_bucket,
                        input_hash,
                        cand["capability_id"],
                        cand["baseline_version"],
                        cand["proposed_version"],
                        cand["change_kind"],
                        cand["risk_level"],
                        1 if cand.get("permissions_changed") else 0,
                        cand["rationale"],
                        json.dumps(cand["diff"], ensure_ascii=False, sort_keys=True),
                        json.dumps(cand["expected_impact"], ensure_ascii=False, sort_keys=True),
                        json.dumps(cand["rollback_plan"], ensure_ascii=False, sort_keys=True),
                        json.dumps(cand, ensure_ascii=False, sort_keys=True),
                    ),
                )
                if cursor.rowcount:
                    new_count += 1
                    stored_candidates.append(dict(cand, candidate_id=cid, candidate_key=key))
                else:
                    conn.execute(
                        "UPDATE evolution_candidates SET last_job_id=? WHERE candidate_key=?",
                        (job_id, key),
                    )
                    existing_row = conn.execute(
                        "SELECT candidate_id, status, deterministic_eval_status, model_eval_status, approval_state "
                        "FROM evolution_candidates WHERE candidate_key=?",
                        (key,),
                    ).fetchone()
                    stored_candidates.append(
                        dict(
                            cand,
                            candidate_id=existing_row[0],
                            candidate_key=key,
                            status=existing_row[1],
                            deterministic_eval_status=existing_row[2],
                            model_eval_status=existing_row[3],
                            approval_state=existing_row[4],
                        )
                    )

            total_bucket = conn.execute(
                "SELECT count(*) FROM evolution_candidates WHERE schedule_bucket=?",
                (schedule_bucket,),
            ).fetchone()[0]

            updated_result = dict(result)
            updated_result["candidates"] = stored_candidates
            updated_result["new_candidates_count"] = new_count
            updated_result["total_candidates_count"] = total_bucket
            conn.execute(
                "UPDATE job_runs SET result_json=? WHERE job_id=?",
                (json.dumps(updated_result, ensure_ascii=False, sort_keys=True), job_id),
            )
            if before_commit is not None:
                before_commit()
            conn.commit()
            return updated_result, False, new_count, total_bucket

    def record_failed_job(
        self,
        *,
        job_id: str,
        job_kind: str,
        schedule_bucket: str,
        input_hash: str,
        capability_head: str | None,
        knowledge_head: str | None,
        capability_snapshot_sha256: str,
        knowledge_snapshot_sha256: str | None,
        observatory_fingerprint: str,
        started_at: str,
        finished_at: str,
        output_ref: str,
        error_code: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO job_runs(job_id, job_kind, schedule_bucket, input_hash, capability_head, "
                "knowledge_head, capability_snapshot_sha256, knowledge_snapshot_sha256, observatory_fingerprint, "
                "status, started_at, finished_at, output_ref, output_sha256, result_json, error_code) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'failed', ?, ?, ?, '', '{}', ?)",
                (
                    job_id,
                    job_kind,
                    schedule_bucket,
                    input_hash,
                    capability_head,
                    knowledge_head,
                    capability_snapshot_sha256,
                    knowledge_snapshot_sha256,
                    observatory_fingerprint,
                    started_at,
                    finished_at,
                    output_ref,
                    error_code,
                ),
            )
            conn.commit()

    def _row_to_candidate(self, row) -> dict:
        details = json.loads(row[22])
        return dict(
            details,
            candidate_id=row[0],
            candidate_key=row[1],
            first_job_id=row[2],
            last_job_id=row[3],
            schedule_bucket=row[4],
            input_hash=row[5],
            capability_id=row[6],
            baseline_version=row[7],
            proposed_version=row[8],
            change_kind=row[9],
            risk_level=row[10],
            status=row[11],
            deterministic_eval_status=row[12],
            model_eval_status=row[13],
            approval_state=row[14],
            reviewer_ref=row[15],
            reviewed_at=row[16],
            permissions_changed=bool(row[17]),
            rationale=row[18],
            diff=json.loads(row[19]),
            expected_impact=json.loads(row[20]),
            rollback_plan=json.loads(row[21]),
        )

    def get_candidate(self, candidate_id: str) -> dict | None:
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise KCEError("INVALID_ARGUMENT", "候选 ID 无效")
        with self._connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT candidate_id, candidate_key, first_job_id, last_job_id, schedule_bucket, input_hash, "
                "capability_id, baseline_version, proposed_version, change_kind, risk_level, status, "
                "deterministic_eval_status, model_eval_status, approval_state, reviewer_ref, reviewed_at, "
                "permissions_changed, rationale, diff_json, expected_impact_json, rollback_plan_json, details_json "
                "FROM evolution_candidates WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
        return None if row is None else self._row_to_candidate(row)

    def list_candidates(self, *, schedule_bucket: str | None = None, status: str | None = None) -> list[dict]:
        clauses, params = [], []
        if schedule_bucket is not None:
            clauses.append("schedule_bucket=?")
            params.append(schedule_bucket)
        if status is not None:
            clauses.append("status=?")
            params.append(status)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._connect(readonly=True) as conn:
            rows = conn.execute(
                "SELECT candidate_id, candidate_key, first_job_id, last_job_id, schedule_bucket, input_hash, "
                "capability_id, baseline_version, proposed_version, change_kind, risk_level, status, "
                "deterministic_eval_status, model_eval_status, approval_state, reviewer_ref, reviewed_at, "
                "permissions_changed, rationale, diff_json, expected_impact_json, rollback_plan_json, details_json "
                f"FROM evolution_candidates {where} ORDER BY schedule_bucket, capability_id, candidate_id",
                tuple(params),
            ).fetchall()
        return [self._row_to_candidate(row) for row in rows]

    def find_completed_eval(self, eval_kind: str, input_hash: str) -> dict | None:
        with self._connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT details_json FROM evolution_eval_runs WHERE eval_kind=? AND input_hash=?",
                (eval_kind, input_hash),
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def persist_eval_run(self, eval_record: dict, *, candidate_update: dict | None = None) -> tuple[dict, bool]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT details_json FROM evolution_eval_runs WHERE eval_kind=? AND input_hash=?",
                (eval_record["eval_kind"], eval_record["input_hash"]),
            ).fetchone()
            if existing is not None:
                return json.loads(existing[0]), True

            conn.execute(
                "INSERT INTO evolution_eval_runs(eval_run_id, candidate_id, schedule_bucket, eval_kind, input_hash, "
                "capability_id, baseline_version, candidate_version, harness, model, evaluator, status, gate_decision, "
                "rejection_reasons_json, baseline_metrics_json, candidate_metrics_json, details_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    eval_record["eval_run_id"],
                    eval_record.get("candidate_id"),
                    eval_record.get("schedule_bucket"),
                    eval_record["eval_kind"],
                    eval_record["input_hash"],
                    eval_record["capability_id"],
                    eval_record["baseline_version"],
                    eval_record["candidate_version"],
                    eval_record["harness"],
                    eval_record["model"],
                    eval_record["evaluator"],
                    eval_record["status"],
                    eval_record["gate_decision"],
                    json.dumps(eval_record["rejection_reasons"], ensure_ascii=False, sort_keys=True),
                    json.dumps(eval_record["baseline_metrics"], ensure_ascii=False, sort_keys=True),
                    json.dumps(eval_record["candidate_metrics"], ensure_ascii=False, sort_keys=True),
                    json.dumps(eval_record, ensure_ascii=False, sort_keys=True),
                    eval_record["created_at"],
                ),
            )
            if candidate_update is not None:
                cid = candidate_update["candidate_id"]
                row = conn.execute(
                    "SELECT status, details_json FROM evolution_candidates WHERE candidate_id=?",
                    (cid,),
                ).fetchone()
                if row is None:
                    raise KCEError("NOT_FOUND", "候选版本不存在")
                if row[0] == "published":
                    raise KCEError("CONFLICT", "已发布能力不可覆盖评测状态")
                details = json.loads(row[1])
                details.update(candidate_update.get("details_patch", {}))
                conn.execute(
                    "UPDATE evolution_candidates SET deterministic_eval_status=?, model_eval_status=?, "
                    "status=?, details_json=? WHERE candidate_id=?",
                    (
                        candidate_update["deterministic_eval_status"],
                        candidate_update["model_eval_status"],
                        candidate_update["status"],
                        json.dumps(details, ensure_ascii=False, sort_keys=True),
                        cid,
                    ),
                )
            conn.commit()
            return eval_record, False

    def update_candidate_review(
        self,
        candidate_id: str,
        *,
        approval_state: str,
        status: str,
        reviewer_ref: str,
        reviewed_at: str,
        review_reason: str | None = None,
    ) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT deterministic_eval_status, status, permissions_changed, details_json "
                "FROM evolution_candidates WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if row is None:
                raise KCEError("NOT_FOUND", "候选版本不存在")
            det_status, cur_status, perms_changed, raw_details = row
            if approval_state == "approved":
                if perms_changed:
                    raise KCEError("FORBIDDEN", "包含未授权权限扩展的候选禁止批准")
                if det_status != "pass" or cur_status in {"rejected", "closed", "rolled_back"}:
                    raise KCEError("CONFLICT", "未通过确定性评测或已关闭的候选禁止批准")
            details = json.loads(raw_details)
            details["review_reason"] = review_reason
            conn.execute(
                "UPDATE evolution_candidates SET approval_state=?, status=?, reviewer_ref=?, reviewed_at=?, details_json=? "
                "WHERE candidate_id=?",
                (
                    approval_state,
                    status,
                    reviewer_ref,
                    reviewed_at,
                    json.dumps(details, ensure_ascii=False, sort_keys=True),
                    candidate_id,
                ),
            )
            conn.commit()
        return self.get_candidate(candidate_id)

    def update_candidate_status(self, candidate_id: str, *, status: str) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("UPDATE evolution_candidates SET status=? WHERE candidate_id=?", (status, candidate_id))
            if cur.rowcount == 0:
                raise KCEError("NOT_FOUND", "候选版本不存在")
            conn.commit()
        return self.get_candidate(candidate_id)

    def record_deployment(self, deployment: dict) -> tuple[dict, bool]:
        idem = deployment.get("idempotency_key")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if idem is not None:
                row = conn.execute(
                    "SELECT details_json FROM capability_deployments WHERE idempotency_key=?",
                    (idem,),
                ).fetchone()
                if row is not None:
                    return json.loads(row[0]), True
            conn.execute(
                "INSERT INTO capability_deployments(deployment_id, capability_root_hash, capability_snapshot_sha256, "
                "capability_git_head, consumer_root, apm_lock_sha256, expected_files_json, action, candidate_id, "
                "actor_ref, idempotency_key, details_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    deployment["deployment_id"],
                    deployment["capability_root_hash"],
                    deployment["capability_snapshot_sha256"],
                    deployment.get("capability_git_head"),
                    deployment.get("consumer_root"),
                    deployment.get("apm_lock_sha256"),
                    json.dumps(deployment.get("expected_files"), ensure_ascii=False, sort_keys=True)
                    if deployment.get("expected_files") is not None
                    else None,
                    deployment["action"],
                    deployment.get("candidate_id"),
                    deployment.get("actor_ref"),
                    idem,
                    json.dumps(deployment, ensure_ascii=False, sort_keys=True),
                    deployment["created_at"],
                ),
            )
            conn.commit()
            return deployment, False

    def get_deployment(self, deployment_id: str) -> dict | None:
        if not isinstance(deployment_id, str) or not deployment_id.strip():
            raise KCEError("INVALID_ARGUMENT", "部署记录 ID 无效")
        with self._connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT details_json FROM capability_deployments WHERE deployment_id=?",
                (deployment_id,),
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def find_deployment_by_idempotency_key(self, idempotency_key: str) -> dict | None:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            return None
        with self._connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT details_json FROM capability_deployments WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
        return None if row is None else json.loads(row[0])

    def latest_deployment(self, *, action: str | None = None) -> dict | None:
        with self._connect(readonly=True) as conn:
            if action is None:
                row = conn.execute("SELECT details_json FROM capability_deployments ORDER BY rowid DESC LIMIT 1").fetchone()
            else:
                row = conn.execute(
                    "SELECT details_json FROM capability_deployments WHERE action=? ORDER BY rowid DESC LIMIT 1",
                    (action,),
                ).fetchone()
        return None if row is None else json.loads(row[0])
