"""固定 runtime 下的单域 SQLite 血缘邻接与任务幂等存储；不保存知识正文。"""
import hashlib
import json
from pathlib import Path

from .._job_utils import DomainSQLiteStore, checked_subpath
from .._compat import resource_path

APP_ID = 0x4B43454C
MIGRATION = resource_path("migrations/002_lineage.sql")


def checked_lineage_path(root: Path, relative: str) -> Path:
    """校验相对路径属于 root，且路径组件不含符号链接或 junction。"""
    return checked_subpath(root, relative, "血缘路径不允许链接")


def recommendation_key(
    domain_id: str,
    schedule_bucket: str,
    *,
    target_id: str,
    target_version: str | None,
    source_id: str | None,
    source_version: str | None,
    reason_code: str,
    impact_basis: str,
) -> str:
    """生成用于周任务幂等去重的稳定建议键。"""
    payload = [
        domain_id,
        schedule_bucket,
        target_id,
        target_version or "",
        source_id or "",
        source_version or "",
        reason_code,
        impact_basis,
    ]
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return "rec-" + hashlib.sha256(raw).hexdigest()


class LineageStore(DomainSQLiteStore):
    """单域血缘邻接表与周报任务持久化；禁止跨库/跨版本自动迁移。"""

    DB_NAME = "lineage.sqlite3"
    APP_ID = APP_ID
    MIGRATION = MIGRATION
    LABEL = "血缘"

    def latest_completed_job(self, job_kind: str = "lineage_weekly", *, max_bucket: str | None = None) -> dict | None:
        with self._connect(readonly=True) as conn:
            if max_bucket is not None:
                row = conn.execute(
                    "SELECT job_id, schedule_bucket, input_hash, knowledge_head, capability_head, "
                    "knowledge_snapshot_sha256, capability_snapshot_sha256, output_ref, output_sha256, result_json "
                    "FROM job_runs WHERE job_kind=? AND status='completed' AND schedule_bucket <= ? "
                    "ORDER BY schedule_bucket DESC, rowid DESC LIMIT 1",
                    (job_kind, max_bucket),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT job_id, schedule_bucket, input_hash, knowledge_head, capability_head, "
                    "knowledge_snapshot_sha256, capability_snapshot_sha256, output_ref, output_sha256, result_json "
                    "FROM job_runs WHERE job_kind=? AND status='completed' ORDER BY rowid DESC LIMIT 1",
                    (job_kind,),
                ).fetchone()
            if row is None:
                return None
            node_rows = conn.execute(
                "SELECT node_id, node_kind, asset_type, version_or_rev, content_sha256, status, "
                "authority_state, relative_path, review_after, exists_flag "
                "FROM lineage_nodes WHERE job_id=?",
                (row[0],),
            ).fetchall()
        nodes = {
            item[0]: dict(
                id=item[0],
                node_kind=item[1],
                asset_type=item[2],
                version_or_rev=item[3],
                content_sha256=item[4],
                status=item[5],
                authority_state=item[6],
                relative_path=item[7],
                review_after=item[8],
                exists=bool(item[9]),
            )
            for item in node_rows
        }
        return dict(
            job_id=row[0],
            schedule_bucket=row[1],
            input_hash=row[2],
            knowledge_head=row[3],
            capability_head=row[4],
            knowledge_snapshot_sha256=row[5],
            capability_snapshot_sha256=row[6],
            output_ref=row[7],
            output_sha256=row[8],
            result=json.loads(row[9]),
            nodes=nodes,
        )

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
                "SELECT count(*) FROM lineage_recommendations WHERE schedule_bucket=?",
                (schedule_bucket,),
            ).fetchone()[0]
        return dict(
            job_id=row[0],
            output_ref=row[1],
            output_sha256=row[2],
            result=json.loads(row[3]),
            total_recommendations_count=total_bucket,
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
        knowledge_head: str | None,
        capability_head: str | None,
        knowledge_snapshot_sha256: str,
        capability_snapshot_sha256: str,
        started_at: str,
        finished_at: str,
        output_ref: str,
        output_sha256: str,
        result: dict,
        nodes: list[dict],
        edges: list[dict],
        recommendations: list[dict],
        before_commit=None,
    ) -> tuple[dict, bool, int, int]:
        """原子持久化已完成任务与推荐记录；同键已存在时幂等复用。"""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT job_id, output_ref, output_sha256, result_json FROM job_runs "
                "WHERE job_kind=? AND input_hash=? AND schedule_bucket=? AND status='completed'",
                (job_kind, input_hash, schedule_bucket),
            ).fetchone()
            if existing is not None:
                total_bucket = conn.execute(
                    "SELECT count(*) FROM lineage_recommendations WHERE schedule_bucket=?",
                    (schedule_bucket,),
                ).fetchone()[0]
                return json.loads(existing[3]), True, 0, total_bucket

            conn.execute(
                "INSERT INTO job_runs(job_id, job_kind, schedule_bucket, input_hash, knowledge_head, "
                "capability_head, knowledge_snapshot_sha256, capability_snapshot_sha256, status, "
                "started_at, finished_at, output_ref, output_sha256, result_json, error_code) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, ?, ?, ?, NULL)",
                (
                    job_id,
                    job_kind,
                    schedule_bucket,
                    input_hash,
                    knowledge_head,
                    capability_head,
                    knowledge_snapshot_sha256,
                    capability_snapshot_sha256,
                    started_at,
                    finished_at,
                    output_ref,
                    output_sha256,
                    json.dumps(result, ensure_ascii=False, sort_keys=True),
                ),
            )
            conn.executemany(
                "INSERT INTO lineage_nodes(job_id, node_id, node_kind, asset_type, version_or_rev, "
                "content_sha256, status, authority_state, relative_path, review_after, exists_flag) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        job_id,
                        node["id"],
                        node["node_kind"],
                        node["asset_type"],
                        node["version_or_rev"],
                        node["content_sha256"],
                        node["status"],
                        node["authority_state"],
                        node["relative_path"],
                        node["review_after"],
                        1 if node["exists"] else 0,
                    )
                    for node in nodes
                ],
            )
            seen_edges = set()
            unique_edges = []
            for edge in edges:
                pk = (job_id, edge["from_id"], edge["from_ver"], edge["edge_type"], edge["to_id"], edge["to_ver"])
                if pk in seen_edges:
                    continue
                seen_edges.add(pk)
                unique_edges.append(
                    (
                        job_id,
                        edge["from_id"],
                        edge["from_ver"],
                        edge["edge_type"],
                        edge["to_id"],
                        edge["to_ver"],
                        edge["provenance"],
                        edge["confidence_kind"],
                    )
                )
            conn.executemany(
                "INSERT INTO relation_edges(job_id, from_id, from_ver, edge_type, to_id, to_ver, "
                "provenance, confidence_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                unique_edges,
            )

            new_count = 0
            for rec in recommendations:
                rec_key = recommendation_key(
                    self.domain_id,
                    schedule_bucket,
                    target_id=rec["target_id"],
                    target_version=rec.get("target_version"),
                    source_id=rec.get("source_id"),
                    source_version=rec.get("source_version"),
                    reason_code=rec["reason_code"],
                    impact_basis=rec["impact_basis"],
                )
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO lineage_recommendations(recommendation_key, first_job_id, "
                    "last_job_id, schedule_bucket, input_hash, target_id, target_kind, target_version, "
                    "source_id, source_version, reason_code, risk_level, impact_basis, action, details_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rec_key,
                        job_id,
                        job_id,
                        schedule_bucket,
                        input_hash,
                        rec["target_id"],
                        rec["target_kind"],
                        rec.get("target_version"),
                        rec.get("source_id"),
                        rec.get("source_version"),
                        rec["reason_code"],
                        rec["risk_level"],
                        rec["impact_basis"],
                        rec["action"],
                        json.dumps(rec, ensure_ascii=False, sort_keys=True),
                    ),
                )
                if cursor.rowcount:
                    new_count += 1
                else:
                    conn.execute(
                        "UPDATE lineage_recommendations SET last_job_id=? WHERE recommendation_key=?",
                        (job_id, rec_key),
                    )

            total_bucket = conn.execute(
                "SELECT count(*) FROM lineage_recommendations WHERE schedule_bucket=?",
                (schedule_bucket,),
            ).fetchone()[0]

            updated_result = dict(result)
            updated_result["new_recommendations_count"] = new_count
            updated_result["total_recommendations_count"] = total_bucket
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
        knowledge_head: str | None,
        capability_head: str | None,
        knowledge_snapshot_sha256: str,
        capability_snapshot_sha256: str,
        started_at: str,
        finished_at: str,
        output_ref: str,
        error_code: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO job_runs(job_id, job_kind, schedule_bucket, input_hash, knowledge_head, "
                "capability_head, knowledge_snapshot_sha256, capability_snapshot_sha256, status, "
                "started_at, finished_at, output_ref, output_sha256, result_json, error_code) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'failed', ?, ?, ?, '', '{}', ?)",
                (
                    job_id,
                    job_kind,
                    schedule_bucket,
                    input_hash,
                    knowledge_head,
                    capability_head,
                    knowledge_snapshot_sha256,
                    capability_snapshot_sha256,
                    started_at,
                    finished_at,
                    output_ref,
                    error_code,
                ),
            )
            conn.commit()
