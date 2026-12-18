CREATE TABLE deployment (singleton INTEGER PRIMARY KEY CHECK(singleton=1), domain_id TEXT NOT NULL);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);
CREATE TABLE job_runs (
    job_id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    knowledge_head TEXT,
    capability_head TEXT,
    knowledge_snapshot_sha256 TEXT NOT NULL,
    capability_snapshot_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    output_ref TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    result_json TEXT NOT NULL,
    error_code TEXT
);
CREATE UNIQUE INDEX job_runs_completed_idempotent
    ON job_runs(job_kind, input_hash, schedule_bucket)
    WHERE status='completed';
CREATE INDEX job_runs_finished ON job_runs(job_kind, status, finished_at);
CREATE TABLE lineage_nodes (
    job_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    node_kind TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    version_or_rev TEXT,
    content_sha256 TEXT,
    status TEXT NOT NULL,
    authority_state TEXT,
    relative_path TEXT,
    review_after TEXT,
    exists_flag INTEGER NOT NULL,
    PRIMARY KEY (job_id, node_id)
);
CREATE TABLE relation_edges (
    job_id TEXT NOT NULL,
    from_id TEXT NOT NULL,
    from_ver TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    to_id TEXT NOT NULL,
    to_ver TEXT NOT NULL,
    provenance TEXT NOT NULL,
    confidence_kind TEXT NOT NULL,
    PRIMARY KEY (job_id, from_id, from_ver, edge_type, to_id, to_ver)
);
CREATE INDEX relation_edges_reverse ON relation_edges(job_id, to_id, from_id);
CREATE TABLE lineage_recommendations (
    recommendation_key TEXT PRIMARY KEY,
    first_job_id TEXT NOT NULL,
    last_job_id TEXT NOT NULL,
    schedule_bucket TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_version TEXT,
    source_id TEXT,
    source_version TEXT,
    reason_code TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    impact_basis TEXT NOT NULL,
    action TEXT NOT NULL,
    details_json TEXT NOT NULL
);
