CREATE TABLE deployment (singleton INTEGER PRIMARY KEY CHECK(singleton=1), domain_id TEXT NOT NULL);
CREATE TABLE schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version(version) VALUES (1);
CREATE TABLE access_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    access_epoch INTEGER NOT NULL
);
INSERT INTO access_state(singleton, access_epoch) VALUES (1, 1);
CREATE TABLE revoked_tokens (
    jti TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    revoked_at TEXT NOT NULL
);
CREATE TABLE revoked_principals (
    principal_hash TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    revoked_at TEXT NOT NULL
);
CREATE TABLE document_acls (
    document_id TEXT PRIMARY KEY,
    domain_id TEXT NOT NULL,
    allowed_principals_json TEXT NOT NULL,
    allowed_groups_json TEXT NOT NULL,
    sensitivity TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL UNIQUE,
    domain_id TEXT NOT NULL,
    principal_hash TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
