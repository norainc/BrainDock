CREATE TABLE deployment (singleton INTEGER PRIMARY KEY CHECK(singleton=1), domain_id TEXT NOT NULL);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);
CREATE TABLE event_log (
    event_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    harness TEXT NOT NULL,
    event_type TEXT NOT NULL,
    asset_kind TEXT NOT NULL,
    asset_id TEXT,
    revision TEXT,
    occurred_at TEXT NOT NULL,
    evidence_kind TEXT NOT NULL,
    result_code TEXT NOT NULL,
    latency_ms INTEGER,
    tokens_in INTEGER,
    tokens_out INTEGER,
    work_ref TEXT
);
CREATE INDEX event_request_type ON event_log(request_id, event_type);
CREATE INDEX event_asset_time ON event_log(asset_id, occurred_at);
CREATE INDEX event_time ON event_log(occurred_at);
