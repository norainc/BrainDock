"""KCE-018：单域企业治理与防篡改哈希链审计存储（离线合成，不连真实企业）。"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .._job_utils import checked_dir, checked_subpath
from ..errors import KCEError
from .._compat import resource_path

APP_ID = 0x4B434550  # "KCEP"
SCHEMA_VERSION = 1
MIGRATION = resource_path("migrations/005_enterprise.sql")
GENESIS_HASH = "0" * 64
SENSITIVITY_LEVELS = ("public", "private", "confidential")


def _compute_entry_hash(
    *,
    audit_id: str,
    domain_id: str,
    principal_hash: str,
    action: str,
    resource_id: str,
    decision: str,
    reason_code: str,
    occurred_at: str,
    prev_hash: str,
) -> str:
    payload = json.dumps(
        dict(
            audit_id=audit_id,
            domain_id=domain_id,
            principal_hash=principal_hash,
            action=action,
            resource_id=resource_id,
            decision=decision,
            reason_code=reason_code,
            occurred_at=occurred_at,
            prev_hash=prev_hash,
        ),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class EnterpriseStore:
    """本域 runtime_root/enterprise.sqlite3 独立 WAL 存储。"""

    def __init__(self, runtime_root: Path, domain_id: str, *, create: bool = False):
        if not isinstance(domain_id, str) or not domain_id.strip():
            raise KCEError("INVALID_ARGUMENT", "domain_id 无效")
        self.runtime_root = checked_dir(runtime_root, "运行")
        self.domain_id = domain_id
        self.path = checked_subpath(self.runtime_root, "enterprise.sqlite3", "企业治理库路径不允许链接")
        self._init_db(create=create)

    def _connect(self, *, create: bool) -> sqlite3.Connection:
        if not create and not self.path.exists():
            raise KCEError("UNAVAILABLE", "企业治理库不存在")
        try:
            conn = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error:
            raise KCEError("UNAVAILABLE", "企业治理库不可用") from None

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
                        raise KCEError("UNAVAILABLE", "企业治理库未初始化")
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute(f"PRAGMA application_id={APP_ID}")
                    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    conn.executescript(MIGRATION.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO deployment(singleton, domain_id) VALUES (1, ?)", (self.domain_id,))
                else:
                    if app_id != APP_ID:
                        raise KCEError("UNSUPPORTED", "企业治理库标识不匹配")
                    if user_ver != SCHEMA_VERSION:
                        raise KCEError("UNSUPPORTED", "不支持的企业治理库版本")
                    row = conn.execute("SELECT domain_id FROM deployment WHERE singleton=1").fetchone()
                    if row is None or row["domain_id"] != self.domain_id:
                        raise KCEError("FORBIDDEN", "企业治理库不属于当前域")
            except KCEError:
                raise
            except sqlite3.Error:
                raise KCEError("UNAVAILABLE", "企业治理库损坏或不可用") from None

    def current_access_epoch(self) -> int:
        with closing(self._connect(create=False)) as conn:
            return int(conn.execute("SELECT access_epoch FROM access_state WHERE singleton=1").fetchone()["access_epoch"])

    def _bump_epoch(self, conn: sqlite3.Connection) -> int:
        conn.execute("UPDATE access_state SET access_epoch = access_epoch + 1 WHERE singleton=1")
        return int(conn.execute("SELECT access_epoch FROM access_state WHERE singleton=1").fetchone()["access_epoch"])

    def revoke_token(self, jti: str, *, reason: str = "revoked") -> int:
        if not isinstance(jti, str) or not jti.strip():
            raise KCEError("INVALID_ARGUMENT", "jti 无效")
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO revoked_tokens(jti, reason, revoked_at) VALUES (?, ?, ?)",
                    (jti, str(reason)[:128], datetime.now(timezone.utc).isoformat()),
                )
                epoch = self._bump_epoch(conn)
                conn.execute("COMMIT")
                return epoch
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def is_token_revoked(self, jti: str) -> bool:
        with closing(self._connect(create=False)) as conn:
            return conn.execute("SELECT 1 FROM revoked_tokens WHERE jti=?", (jti,)).fetchone() is not None

    def revoke_principal(self, principal_hash: str, *, reason: str = "revoked") -> int:
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO revoked_principals(principal_hash, reason, revoked_at) VALUES (?, ?, ?)",
                    (principal_hash, str(reason)[:128], datetime.now(timezone.utc).isoformat()),
                )
                epoch = self._bump_epoch(conn)
                conn.execute("COMMIT")
                return epoch
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def is_principal_revoked(self, principal_hash: str) -> bool:
        with closing(self._connect(create=False)) as conn:
            return conn.execute("SELECT 1 FROM revoked_principals WHERE principal_hash=?", (principal_hash,)).fetchone() is not None

    def upsert_document_acl(
        self,
        document_id: str,
        *,
        allowed_principals: list[str] | None = None,
        allowed_groups: list[str] | None = None,
        sensitivity: str = "private",
    ) -> dict:
        if not isinstance(document_id, str) or not document_id.strip():
            raise KCEError("INVALID_ARGUMENT", "document_id 无效")
        if sensitivity not in SENSITIVITY_LEVELS:
            raise KCEError("INVALID_ARGUMENT", "sensitivity 无效")
        principals = sorted(set(allowed_principals or ()))
        groups = sorted(set(allowed_groups or ()))
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    INSERT INTO document_acls(
                        document_id, domain_id, allowed_principals_json,
                        allowed_groups_json, sensitivity, revoked, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 0, ?)
                    ON CONFLICT(document_id) DO UPDATE SET
                        allowed_principals_json=excluded.allowed_principals_json,
                        allowed_groups_json=excluded.allowed_groups_json,
                        sensitivity=excluded.sensitivity,
                        revoked=0,
                        updated_at=excluded.updated_at
                    """,
                    (document_id, self.domain_id, json.dumps(principals), json.dumps(groups), sensitivity, now_iso),
                )
                epoch = self._bump_epoch(conn)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return dict(
            document_id=document_id,
            domain_id=self.domain_id,
            allowed_principals=principals,
            allowed_groups=groups,
            sensitivity=sensitivity,
            revoked=False,
            access_epoch=epoch,
        )

    def get_document_acl(self, document_id: str) -> dict | None:
        with closing(self._connect(create=False)) as conn:
            row = conn.execute("SELECT * FROM document_acls WHERE document_id=?", (document_id,)).fetchone()
            if row is None:
                return None
            return dict(
                document_id=row["document_id"],
                domain_id=row["domain_id"],
                allowed_principals=json.loads(row["allowed_principals_json"]),
                allowed_groups=json.loads(row["allowed_groups_json"]),
                sensitivity=row["sensitivity"],
                revoked=bool(row["revoked"]),
                updated_at=row["updated_at"],
            )

    def revoke_document(self, document_id: str) -> int:
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    "UPDATE document_acls SET revoked=1, updated_at=? WHERE document_id=?",
                    (datetime.now(timezone.utc).isoformat(), document_id),
                )
                if cur.rowcount == 0:
                    raise KCEError("NOT_FOUND", "文档 ACL 不存在")
                epoch = self._bump_epoch(conn)
                conn.execute("COMMIT")
                return epoch
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def append_audit(
        self,
        *,
        principal_hash: str,
        action: str,
        resource_id: str,
        decision: str,
        reason_code: str,
        occurred_at: str,
        extra: dict | None = None,
    ) -> dict:
        if extra:
            raise KCEError("INVALID_ARGUMENT", "企业审计日志禁止附加自由字段、原文或查询内容")
        if decision not in {"allow", "deny"}:
            raise KCEError("INVALID_ARGUMENT", "审计 decision 无效")
        if not isinstance(principal_hash, str) or len(principal_hash) != 64:
            raise KCEError("INVALID_ARGUMENT", "principal_hash 必须为 64 位脱敏摘要")
        audit_id = "aud-" + uuid4().hex
        with closing(self._connect(create=False)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                prev_row = conn.execute("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
                prev_hash = prev_row["entry_hash"] if prev_row is not None else GENESIS_HASH
                entry_hash = _compute_entry_hash(
                    audit_id=audit_id,
                    domain_id=self.domain_id,
                    principal_hash=principal_hash,
                    action=action,
                    resource_id=resource_id,
                    decision=decision,
                    reason_code=reason_code,
                    occurred_at=occurred_at,
                    prev_hash=prev_hash,
                )
                conn.execute(
                    """
                    INSERT INTO audit_log(
                        audit_id, domain_id, principal_hash, action, resource_id,
                        decision, reason_code, occurred_at, prev_hash, entry_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id, self.domain_id, principal_hash, action, resource_id,
                        decision, reason_code, occurred_at, prev_hash, entry_hash,
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return dict(audit_id=audit_id, prev_hash=prev_hash, entry_hash=entry_hash)

    def verify_audit_chain(self) -> dict:
        with closing(self._connect(create=False)) as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()
        expected_prev = GENESIS_HASH
        for row in rows:
            if row["domain_id"] != self.domain_id:
                raise KCEError("FORBIDDEN", "审计日志包含跨域记录")
            if row["prev_hash"] != expected_prev:
                raise KCEError("CONFLICT", "审计日志哈希链断裂或存在删除")
            recomputed = _compute_entry_hash(
                audit_id=row["audit_id"],
                domain_id=row["domain_id"],
                principal_hash=row["principal_hash"],
                action=row["action"],
                resource_id=row["resource_id"],
                decision=row["decision"],
                reason_code=row["reason_code"],
                occurred_at=row["occurred_at"],
                prev_hash=row["prev_hash"],
            )
            if recomputed != row["entry_hash"]:
                raise KCEError("CONFLICT", "审计日志内容已被篡改")
            expected_prev = row["entry_hash"]
        return dict(domain_id=self.domain_id, entries=len(rows), chain_valid=True, head_hash=expected_prev)
