"""KCE-017：周治理调度、幂等锁、有限重试、离线补跑、增量 Wiki 维护与可选 AWR 降级测试。"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from test_basic_memory import FileBackend, document
from test_foundation import note
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
NONE_PERMS = dict(filesystem="none", network=False, database="none")


def _write_lf(path: Path, text: str) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.replace("\r\n", "\n").encode("utf-8")
    path.write_bytes(raw)
    return raw


def _make_skill(cap_root: Path, rel_dir: str, *, cap_id: str, name: str, version: str = "0.1.0", knowledge_refs: list[str] | None = None) -> Path:
    directory = cap_root / rel_dir
    directory.mkdir(parents=True, exist_ok=True)
    body = f"---\nname: {name}\nversion: '{version}'\ndescription: Synthetic skill {name}\n---\n# {name}\nStatic check.\n"
    body_bytes = _write_lf(directory / "SKILL.md", body)
    manifest = dict(
        id=cap_id,
        name=name,
        version=version,
        kind="skill",
        domain="demo",
        status="stable",
        description=f"Synthetic skill {name}",
        triggers=[name],
        inputs=["fixture"],
        outputs=["report"],
        knowledge_refs=list(knowledge_refs or []),
        required_dependencies=[],
        optional_dependencies=[],
        permissions=dict(NONE_PERMS),
        cost=dict(instruction_tokens=200, estimated_tool_calls=0),
        compatibility={"codex": "supported"},
        source_ref="local-authored-synthetic:kce017",
        license="MIT",
        content_sha256=hashlib.sha256(body_bytes).hexdigest(),
        resources={},
    )
    _write_lf(directory / "capability.yaml", yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False))
    return directory


class SchedulerAndMaintenanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.knowledge_root = self.base / "knowledge"
        self.capability_root = self.base / "capabilities"
        self.runtime_root = self.base / "runtime"
        for d in (self.knowledge_root, self.capability_root, self.runtime_root):
            d.mkdir(parents=True)
        (self.knowledge_root / "inbox").mkdir()
        _write_lf(self.knowledge_root / "inbox/.gitignore", "*\n")
        self.authority = PublicationAuthority.bootstrap(self.knowledge_root, "demo")
        self.backend = FileBackend(self.knowledge_root)
        self.adapter = KnowledgeAdapter(self.knowledge_root, "demo", self.backend, self.authority.lookup)

    async def _publish(self, rel_draft: str, rel_target: str, meta: dict, body: str) -> dict:
        _write_lf(self.knowledge_root / rel_draft, document(meta, body))
        prep = self.authority.prepare(rel_draft, rel_target, normalizer=lambda _: None)

        async def _noop():
            return None

        return await self.authority.approve(prep["candidate_id"], prep["sha256"], indexer=_noop, backend=self.backend)

    async def test_concurrent_job_lock_refused_and_never_stolen(self):
        from kce_core.scheduler import acquire_job_lock, run_weekly_wiki_maintenance

        await self._publish(
            "inbox/w1.md",
            "wiki/w1.md",
            note() | {"id": "KB-W1", "embed": False, "review_after": "2026-11-01"},
            "## Quick Knowledge\nShort summary.\n\n## Evidence\n- Synthetic\n",
        )
        with acquire_job_lock(self.runtime_root, "demo", "wiki_weekly"):
            with self.assertRaises(KCEError) as err:
                run_weekly_wiki_maintenance(
                    self.knowledge_root,
                    self.runtime_root,
                    "demo",
                    schedule_bucket="2026-W51",
                    as_of=NOW,
                )
            self.assertEqual(err.exception.code, "CONFLICT")

        # After lock release, normal run succeeds.
        res = run_weekly_wiki_maintenance(
            self.knowledge_root,
            self.runtime_root,
            "demo",
            schedule_bucket="2026-W51",
            as_of=NOW,
        )
        self.assertEqual(res["status"], "completed")

    async def test_retry_exhaustion_backoff_and_preserves_previous_valid_artifact(self):
        from kce_core.scheduler import run_scheduled_job

        await self._publish(
            "inbox/w1.md",
            "wiki/w1.md",
            note() | {"id": "KB-W1", "embed": False},
            "## Quick Knowledge\nValid summary.\n\n## Evidence\n- Synthetic\n",
        )
        _make_skill(self.capability_root, "skills/s1", cap_id="skill.s1", name="s1", knowledge_refs=["KB-W1"])

        # First valid run produces report for W50.
        first = run_scheduled_job(
            job_kind="wiki",
            knowledge_root=self.knowledge_root,
            capability_root=self.capability_root,
            runtime_root=self.runtime_root,
            domain_id="demo",
            schedule_bucket="2026-W50",
            as_of=NOW,
        )
        w50_report = self.runtime_root / first["result"]["report_path"]
        w50_bytes = w50_report.read_bytes()

        # Transient UNAVAILABLE retries exactly max_retries=3 with exponential backoff, then fails closed.
        sleeps: list[float] = []
        attempts = {"n": 0}

        def always_unavailable():
            attempts["n"] += 1
            raise KCEError("UNAVAILABLE", "synthetic transient outage")

        with self.assertRaises(KCEError) as err:
            run_scheduled_job(
                job_kind="wiki",
                knowledge_root=self.knowledge_root,
                capability_root=self.capability_root,
                runtime_root=self.runtime_root,
                domain_id="demo",
                schedule_bucket="2026-W51",
                as_of=NOW,
                max_retries=3,
                base_backoff_seconds=1.0,
                sleep_fn=sleeps.append,
                job_callable=always_unavailable,
            )
        self.assertEqual(err.exception.code, "UNAVAILABLE")
        self.assertEqual(attempts["n"], 3)
        self.assertEqual(sleeps, [1.0, 2.0])
        # Previous valid report is preserved untouched!
        self.assertEqual(w50_report.read_bytes(), w50_bytes)

        # Non-retryable FORBIDDEN fails immediately on attempt 1 with zero sleep.
        sleeps_forbidden: list[float] = []
        attempts_forbidden = {"n": 0}

        def forbidden_fail():
            attempts_forbidden["n"] += 1
            raise KCEError("FORBIDDEN", "policy denied")

        with self.assertRaises(KCEError) as err_f:
            run_scheduled_job(
                job_kind="wiki",
                knowledge_root=self.knowledge_root,
                capability_root=self.capability_root,
                runtime_root=self.runtime_root,
                domain_id="demo",
                schedule_bucket="2026-W51",
                as_of=NOW,
                max_retries=3,
                sleep_fn=sleeps_forbidden.append,
                job_callable=forbidden_fail,
            )
        self.assertEqual(err_f.exception.code, "FORBIDDEN")
        self.assertEqual(attempts_forbidden["n"], 1)
        self.assertEqual(sleeps_forbidden, [])

        # Failure runs are recorded in scheduler.sqlite3.
        with closing(sqlite3.connect(self.runtime_root / "scheduler.sqlite3")) as conn:
            failed_rows = conn.execute("SELECT status, attempts, error_code FROM schedule_runs WHERE status='failed'").fetchall()
        self.assertEqual(len(failed_rows), 2)
        self.assertEqual(failed_rows[0], ("failed", 3, "UNAVAILABLE"))
        self.assertEqual(failed_rows[1], ("failed", 1, "FORBIDDEN"))

    async def test_incremental_wiki_maintenance_draft_only_no_secrets_and_a11_unblocked(self):
        from kce_core.scheduler import run_weekly_wiki_maintenance
        from kce_core.scheduler import wiki_maintenance as wm

        secret_canary = "SYNTHETIC_WIKI_MAINT_SECRET_DO_NOT_LEAK"
        pub_src = await self._publish(
            "inbox/src.md",
            "wiki/src.md",
            note() | {"id": "KB-SRC", "type": "source", "embed": False},
            f"## Quick Knowledge\n{secret_canary}\n\n## Evidence\n- Root\n",
        )
        # Wiki note referencing old revision + expired review_after + missing Evidence section
        pub_wiki = await self._publish(
            "inbox/w1.md",
            "wiki/w1.md",
            note()
            | {
                "id": "KB-WIKI",
                "type": "concept",
                "embed": False,
                "review_after": "2026-11-01",
                "related": [{"target": pub_src["id"], "type": "derived_from", "revision": "1"}],
            },
            "## Quick Knowledge\n" + ("Long line. " * 260) + "\n",
        )
        # Upgrade source to revision 2 so KB-WIKI becomes stale_source!
        _write_lf(
            self.knowledge_root / "inbox/src-v2.md",
            document(note() | {"id": pub_src["id"], "type": "source", "embed": False}, f"## Quick Knowledge\nUpdated {secret_canary}\n\n## Evidence\n- Root v2\n"),
        )
        prep_v2 = self.authority.prepare(
            "inbox/src-v2.md",
            "wiki/src.md",
            asset_id=pub_src["id"],
            expected_revision=1,
            expected_checksum=pub_src["checksum"],
            normalizer=lambda _: None,
        )

        async def _noop_v2():
            return None

        await self.authority.approve(prep_v2["candidate_id"], prep_v2["sha256"], indexer=_noop_v2, backend=self.backend)

        # Before snapshot of approved knowledge files
        before_wiki_bytes = (self.knowledge_root / "wiki/w1.md").read_bytes()
        before_pub_bytes = (self.knowledge_root / ".knowledge/publications.json").read_bytes()

        res = run_weekly_wiki_maintenance(
            self.knowledge_root,
            self.runtime_root,
            "demo",
            schedule_bucket="2026-W51",
            as_of=NOW,
        )
        self.assertEqual(res["status"], "completed")
        self.assertFalse(res["idempotent_reused"])
        self.assertEqual(res["auto_published"], False)
        # Approved files and publications.json must NOT be modified!
        self.assertEqual((self.knowledge_root / "wiki/w1.md").read_bytes(), before_wiki_bytes)
        self.assertEqual((self.knowledge_root / ".knowledge/publications.json").read_bytes(), before_pub_bytes)

        reasons = {c["reason"] for c in res["candidates"]}
        self.assertTrue({"stale_source", "expired_review", "oversized_wiki", "missing_sections"}.issubset(reasons))

        report_path = self.runtime_root / res["report_path"]
        report_bytes = report_path.read_bytes()
        self.assertNotIn(secret_canary.encode("utf-8"), report_bytes)
        self.assertNotIn(secret_canary.encode("utf-8"), (self.runtime_root / "scheduler.sqlite3").read_bytes())

        # Rerun idempotency
        res2 = run_weekly_wiki_maintenance(
            self.knowledge_root,
            self.runtime_root,
            "demo",
            schedule_bucket="2026-W51",
            as_of=NOW,
        )
        self.assertTrue(res2["idempotent_reused"])
        self.assertEqual(res2["job_id"], res["job_id"])
        self.assertEqual(report_path.read_bytes(), report_bytes)

        # Report tamper -> CONFLICT
        report_path.write_bytes(report_bytes + b"\nTAMPERED\n")
        with self.assertRaises(KCEError) as err_t:
            run_weekly_wiki_maintenance(
                self.knowledge_root,
                self.runtime_root,
                "demo",
                schedule_bucket="2026-W51",
                as_of=NOW,
            )
        self.assertEqual(err_t.exception.code, "CONFLICT")
        report_path.write_bytes(report_bytes)

        # A11 concurrent revocation is synchronous and triggers CONFLICT in maintenance job
        orig_stamp = self.authority.commit_stamp
        calls = {"n": 0}

        def drifting_stamp(auth):
            calls["n"] += 1
            if calls["n"] >= 2:
                self.authority.revoke(pub_wiki["id"], expected_revision=1)
            return orig_stamp()

        with patch.object(wm, "_authority_stamp", side_effect=drifting_stamp):
            with self.assertRaises(KCEError) as err_a11:
                run_weekly_wiki_maintenance(
                    self.knowledge_root,
                    self.runtime_root,
                    "demo",
                    schedule_bucket="2026-W52",
                    as_of=NOW,
                )
            self.assertEqual(err_a11.exception.code, "CONFLICT")
        with self.assertRaises(KCEError) as err_read:
            await self.adapter.read(pub_wiki["id"])
        self.assertEqual(err_read.exception.code, "FORBIDDEN")

    async def test_weekly_governance_resume_backfill_and_awr_degradation_and_cli(self):
        from kce_core.adapters.awr import AWRAdapter
        from kce_core.scheduler import run_weekly_governance

        await self._publish(
            "inbox/k1.md",
            "wiki/k1.md",
            note() | {"id": "KB-1", "embed": False},
            "## Quick Knowledge\nSummary.\n\n## Evidence\n- Synthetic\n",
        )
        _make_skill(self.capability_root, "skills/s1", cap_id="skill.s1", name="s1", knowledge_refs=["KB-1"])

        # AWR unavailable degrades cleanly, does not block governance, and stores no task state copy.
        awr_down = AWRAdapter(domain_id="demo", cli_runner=lambda args: (_ for _ in ()).throw(FileNotFoundError("awr missing")))
        probe_down = awr_down.read_opaque_work_ref()
        self.assertEqual(probe_down["awr_status"], "unavailable")
        self.assertIsNone(probe_down["work_ref"])

        # AWR available returns only opaque work_ref (no task body/checkpoint copied)
        awr_ok = AWRAdapter(
            domain_id="demo",
            cli_runner=lambda args: json.dumps({"active_work_id": "KCE-017", "domain_id": "demo", "checkpoints": ["SHOULD_NOT_COPY"]}),
        )
        probe_ok = awr_ok.read_opaque_work_ref()
        self.assertEqual(probe_ok["awr_status"], "available")
        self.assertEqual(probe_ok["work_ref"], "KCE-017")
        self.assertNotIn("checkpoints", probe_ok)

        # Cross-domain AWR work_ref refused
        awr_cross = AWRAdapter(
            domain_id="demo",
            cli_runner=lambda args: json.dumps({"active_work_id": "KCE-017", "domain_id": "other-domain"}),
        )
        with self.assertRaises(KCEError) as err_cross:
            awr_cross.read_opaque_work_ref()
        self.assertEqual(err_cross.exception.code, "FORBIDDEN")

        # Backfill 2 missed weeks (2026-W50, 2026-W51) without duplicate publishing
        backfill = run_weekly_governance(
            self.knowledge_root,
            self.capability_root,
            self.runtime_root,
            "demo",
            schedule_buckets=["2026-W50", "2026-W51"],
            as_of=NOW,
            awr_adapter=awr_down,
        )
        self.assertEqual(backfill["status"], "completed")
        self.assertEqual(len(backfill["buckets"]), 2)
        self.assertEqual(backfill["awr_status"], "unavailable")
        self.assertIsNone(backfill["work_ref"])
        self.assertTrue((self.runtime_root / "reports/lineage/2026-W50.md").is_file())
        self.assertTrue((self.runtime_root / "reports/evolution/2026-W50.md").is_file())
        self.assertTrue((self.runtime_root / "reports/wiki/2026-W50.md").is_file())
        self.assertTrue((self.runtime_root / "reports/wiki/2026-W51.md").is_file())

        # Rerunning backfill is fully idempotent across all 3 jobs per bucket
        backfill2 = run_weekly_governance(
            self.knowledge_root,
            self.capability_root,
            self.runtime_root,
            "demo",
            schedule_buckets=["2026-W50", "2026-W51"],
            as_of=NOW,
            awr_adapter=awr_ok,
        )
        for bucket in backfill2["buckets"]:
            self.assertTrue(bucket["jobs"]["lineage"]["idempotent_reused"])
            self.assertTrue(bucket["jobs"]["evolution"]["idempotent_reused"])
            self.assertTrue(bucket["jobs"]["wiki"]["idempotent_reused"])
        self.assertEqual(backfill2["work_ref"], "KCE-017")
        self.assertNotIn(b"SHOULD_NOT_COPY", (self.runtime_root / "scheduler.sqlite3").read_bytes())

        # CLI `job run --kind wiki` and `job run --kind weekly`
        config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        config.update(domain_id="demo", knowledge_root="knowledge", capability_root="capabilities", runtime_root="runtime")
        config_path = self.base / "deployment.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "packages")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        cli_wiki = subprocess.run(
            [sys.executable, "-m", "kce_core", "job", "run", "--config", str(config_path), "--kind", "wiki", "--week", "2026-W51", "--as-of", "2026-12-18"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(cli_wiki.returncode, 0, cli_wiki.stderr)
        self.assertEqual(json.loads(cli_wiki.stdout)["data"]["job_kind"], "wiki_weekly")

        cli_weekly = subprocess.run(
            [sys.executable, "-m", "kce_core", "job", "run", "--config", str(config_path), "--kind", "weekly", "--week", "2026-W51", "--as-of", "2026-12-18"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(cli_weekly.returncode, 0, cli_weekly.stderr)
        self.assertEqual(json.loads(cli_weekly.stdout)["data"]["status"], "completed")


if __name__ == "__main__":
    unittest.main()
