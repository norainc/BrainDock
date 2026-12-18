CREATE TABLE deployment (singleton INTEGER PRIMARY KEY CHECK(singleton=1), domain_id TEXT NOT NULL);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);
CREATE TABLE wiki_job_runs (
    job_id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    knowledge_head TEXT,
    knowledge_snapshot_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    output_ref TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    result_json TEXT NOT NULL,
    error_code TEXT
);
CREATE UNIQUE INDEX wiki_job_runs_completed_idempotent
    ON wiki_job_runs(job_kind, input_hash, schedule_bucket)
    WHERE status='completed';
CREATE TABLE wiki_candidates (
    candidate_key TEXT PRIMARY KEY,
    first_job_id TEXT NOT NULL,
    last_job_id TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    note_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL,
    details_json TEXT NOT NULL
);
CREATE TABLE schedule_runs (
    run_id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    error_code TEXT,
    work_ref TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    summary_json TEXT NOT NULL
);
CREATE INDEX schedule_runs_lookup ON schedule_runs(job_kind, schedule_bucket, status);
