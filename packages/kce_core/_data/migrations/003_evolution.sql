CREATE TABLE deployment (singleton INTEGER PRIMARY KEY CHECK(singleton=1), domain_id TEXT NOT NULL);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);
CREATE TABLE job_runs (
    job_id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    capability_head TEXT,
    knowledge_head TEXT,
    capability_snapshot_sha256 TEXT NOT NULL,
    knowledge_snapshot_sha256 TEXT,
    observatory_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    output_ref TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    result_json TEXT NOT NULL,
    error_code TEXT
);
CREATE UNIQUE INDEX evolution_job_runs_completed_idempotent
    ON job_runs(job_kind, input_hash, schedule_bucket)
    WHERE status='completed';
CREATE INDEX evolution_job_runs_finished ON job_runs(job_kind, status, finished_at);
CREATE TABLE evolution_groups (
    job_id TEXT NOT NULL,
    capability_id TEXT NOT NULL,
    version TEXT NOT NULL,
    harness TEXT NOT NULL,
    task_type TEXT NOT NULL,
    total_requests INTEGER NOT NULL,
    valid_sample_count INTEGER NOT NULL,
    observation_only INTEGER NOT NULL,
    tool_invoked_count INTEGER NOT NULL,
    tool_completed_count INTEGER NOT NULL,
    tool_completed_ok_count INTEGER NOT NULL,
    tool_execution_success_rate REAL,
    task_evaluated_count INTEGER NOT NULL,
    task_ok_count INTEGER NOT NULL,
    task_failed_count INTEGER NOT NULL,
    task_conflicting_count INTEGER NOT NULL,
    task_unknown_count INTEGER NOT NULL,
    task_self_report_count INTEGER NOT NULL,
    task_success_rate REAL,
    tokens_in_median REAL,
    tokens_in_p95 REAL,
    tokens_known_samples INTEGER NOT NULL,
    tool_calls_median REAL,
    tool_calls_known_samples INTEGER NOT NULL,
    latency_ms_median REAL,
    latency_ms_p95 REAL,
    latency_known_samples INTEGER NOT NULL,
    metrics_json TEXT NOT NULL,
    PRIMARY KEY (job_id, capability_id, version, harness, task_type)
);
CREATE TABLE evolution_candidates (
    candidate_id TEXT PRIMARY KEY,
    candidate_key TEXT NOT NULL UNIQUE,
    first_job_id TEXT NOT NULL,
    last_job_id TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    capability_id TEXT NOT NULL,
    baseline_version TEXT NOT NULL,
    proposed_version TEXT NOT NULL,
    change_kind TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    status TEXT NOT NULL,
    deterministic_eval_status TEXT NOT NULL,
    model_eval_status TEXT NOT NULL,
    approval_state TEXT NOT NULL,
    reviewer_ref TEXT,
    reviewed_at TEXT,
    permissions_changed INTEGER NOT NULL,
    rationale TEXT NOT NULL,
    diff_json TEXT NOT NULL,
    expected_impact_json TEXT NOT NULL,
    rollback_plan_json TEXT NOT NULL,
    details_json TEXT NOT NULL
);
CREATE INDEX evolution_candidates_bucket ON evolution_candidates(schedule_bucket, capability_id, status);
CREATE TABLE evolution_eval_runs (
    eval_run_id TEXT PRIMARY KEY,
    candidate_id TEXT,
    schedule_bucket TEXT,
    eval_kind TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    capability_id TEXT NOT NULL,
    baseline_version TEXT NOT NULL,
    candidate_version TEXT NOT NULL,
    harness TEXT NOT NULL,
    model TEXT NOT NULL,
    evaluator TEXT NOT NULL,
    status TEXT NOT NULL,
    gate_decision TEXT NOT NULL,
    rejection_reasons_json TEXT NOT NULL,
    baseline_metrics_json TEXT NOT NULL,
    candidate_metrics_json TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX evolution_eval_runs_idempotent
    ON evolution_eval_runs(eval_kind, input_hash);
CREATE TABLE capability_deployments (
    deployment_id TEXT PRIMARY KEY,
    capability_root_hash TEXT NOT NULL,
    capability_snapshot_sha256 TEXT NOT NULL,
    capability_git_head TEXT,
    consumer_root TEXT,
    apm_lock_sha256 TEXT,
    expected_files_json TEXT,
    action TEXT NOT NULL,
    candidate_id TEXT,
    actor_ref TEXT,
    idempotency_key TEXT UNIQUE,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
