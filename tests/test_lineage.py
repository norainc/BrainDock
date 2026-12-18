"""KCE-015：Lineage 周报与变更影响分析的确定性负向与 A15 测试。"""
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


def _git(root: Path, *args: str) -> str:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CEILING_DIRECTORIES=str(root.parent),
        GIT_AUTHOR_NAME="KCE Synthetic",
        GIT_AUTHOR_EMAIL="kce-synthetic@example.invalid",
        GIT_COMMITTER_NAME="KCE Synthetic",
        GIT_COMMITTER_EMAIL="kce-synthetic@example.invalid",
    )
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull, "-C", str(root), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result.stdout.strip()


def _init_git(root: Path) -> str:
    _git(root, "init", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial synthetic snapshot")
    return _git(root, "rev-parse", "HEAD")


def _write_lf(path: Path, text: str) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.replace("\r\n", "\n").encode("utf-8")
    path.write_bytes(raw)
    return raw


def _make_capability(
    cap_root: Path,
    rel_dir: str,
    *,
    cap_id: str,
    name: str,
    version: str = "0.1.0",
    kind: str = "skill",
    status: str = "stable",
    knowledge_refs: list[str] | None = None,
    required_dependencies: list[str] | None = None,
    optional_dependencies: list[str] | None = None,
    source_ref: str = "local-authored-synthetic:kce015",
    body_text: str | None = None,
    body_filename: str | None = None,
) -> Path:
    directory = cap_root / rel_dir
    directory.mkdir(parents=True, exist_ok=True)
    filename = body_filename or ("SKILL.md" if kind == "skill" else f"{kind.upper()}.md")
    body = body_text or (
        f"---\nname: {name}\nversion: '{version}'\ndescription: Synthetic {kind} fixture\n---\n"
        f"Run synthetic {kind} procedure.\n"
    )
    body_bytes = _write_lf(directory / filename, body)
    manifest = dict(
        id=cap_id,
        name=name,
        version=version,
        kind=kind,
        domain="demo",
        status=status,
        description=f"Synthetic {kind} fixture",
        triggers=[name],
        inputs=["fixture"],
        outputs=["report"],
        knowledge_refs=list(knowledge_refs or []),
        required_dependencies=list(required_dependencies or []),
        optional_dependencies=list(optional_dependencies or []),
        permissions=dict(NONE_PERMS),
        cost=dict(instruction_tokens=50, estimated_tool_calls=0),
        compatibility=dict(codex="supported"),
        source_ref=source_ref,
        license="MIT",
        content_sha256=hashlib.sha256(body_bytes).hexdigest(),
        resources={},
    )
    _write_lf(directory / "capability.yaml", yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False))
    return directory


class LineageNegativeAndA15Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.knowledge_root = self.base / "knowledge"
        self.capability_root = self.base / "capabilities"
        self.runtime_root = self.base / "runtime"
        for root in (self.knowledge_root, self.capability_root, self.runtime_root):
            root.mkdir()
        for folder in ("inbox", "sources", "wiki", "experience"):
            (self.knowledge_root / folder).mkdir()
        self.authority = PublicationAuthority.bootstrap(self.knowledge_root, "demo")
        self.backend = FileBackend(self.knowledge_root)
        self.adapter = KnowledgeAdapter(self.knowledge_root, "demo", self.backend, self.authority.lookup)

    def _run(self, **kwargs):
        from kce_core.lineage import run_weekly_lineage

        return run_weekly_lineage(
            self.knowledge_root,
            self.capability_root,
            self.runtime_root,
            "demo",
            as_of=NOW,
            **kwargs,
        )

    async def _publish_note(self, draft_rel: str, target_rel: str, metadata: dict, body: str = "# Synthetic\n", *, asset_id=None, expected_revision=0, expected_checksum=None):
        _write_lf(self.knowledge_root / draft_rel, document(metadata | {"embed": False}, body))
        prepared = self.authority.prepare(
            draft_rel,
            target_rel,
            normalizer=lambda vault: None,
            asset_id=asset_id,
            expected_revision=expected_revision,
            expected_checksum=expected_checksum,
        )
        async def _noop_index():
            return None
        return await self.authority.approve(
            prepared["candidate_id"],
            prepared["sha256"],
            indexer=_noop_index,
            backend=self.backend,
        )

    def _snapshot_tree(self, root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(root).parts
        }

    def test_missing_references_reported_without_fabrication_or_auto_fix(self):
        meta = note() | {
            "id": "KB-WIKI-MISSING",
            "status": "reviewed",
            "sources": ["SRC-MISSING-001"],
            "related": [{"target": "KB-MISSING-REL", "type": "depends_on", "revision": "1"}],
        }
        _write_lf(self.knowledge_root / "wiki/missing.md", document(meta, "## Quick Knowledge\nMissing ref test.\n"))
        _make_capability(
            self.capability_root,
            "skills/demo-skill",
            cap_id="skill.demo-skill",
            name="demo-skill",
            knowledge_refs=["KB-WIKI-MISSING", "KB-NONEXISTENT"],
        )
        _make_capability(
            self.capability_root,
            "workflows/demo-workflow",
            cap_id="workflow.demo-workflow",
            name="demo-workflow",
            kind="workflow",
            required_dependencies=["skill.demo-skill@0.1.0", "skill.missing@0.1.0"],
        )

        before_k = self._snapshot_tree(self.knowledge_root)
        before_c = self._snapshot_tree(self.capability_root)

        result = self._run()
        kinds = {item["kind"] for item in result["findings"]}
        self.assertIn("missing_ref", kinds)
        missing_targets = {item["target_id"] for item in result["findings"] if item["kind"] == "missing_ref"}
        self.assertEqual(missing_targets, {"SRC-MISSING-001", "KB-MISSING-REL", "KB-NONEXISTENT", "skill.missing"})
        self.assertFalse(result["auto_published"])
        self.assertEqual(self._snapshot_tree(self.knowledge_root), before_k)
        self.assertEqual(self._snapshot_tree(self.capability_root), before_c)

    def test_conflicts_duplicates_version_mismatch_and_expired_review_never_auto_edit(self):
        src_meta = note() | {"id": "SRC-001", "type": "source", "status": "verified", "revision": 2, "sources": []}
        _write_lf(self.knowledge_root / "sources/src-001.md", document(src_meta, "## Evidence\nSource v2.\n"))

        wiki_a = note() | {
            "id": "KB-A",
            "status": "reviewed",
            "sources": ["SRC-001"],
            "review_after": "2026-11-01",
            "related": [
                {"target": "SRC-001", "type": "derived_from", "revision": "1"},
                {"target": "KB-B", "type": "contradicts"},
            ],
        }
        wiki_b = note() | {
            "id": "KB-B",
            "status": "deprecated",
            "sources": ["SRC-001"],
            "related": [],
        }
        _write_lf(self.knowledge_root / "wiki/a.md", document(wiki_a, "## Quick Knowledge\nA.\n"))
        _write_lf(self.knowledge_root / "wiki/b.md", document(wiki_b, "## Quick Knowledge\nB.\n"))
        _write_lf(self.knowledge_root / "experience/orphan.md", document(
            note() | {"id": "KB-ORPHAN", "type": "experience", "status": "reviewed", "sources": ["SRC-ABSENT"]},
            "# Orphan\n",
        ))
        _write_lf(self.knowledge_root / "wiki/dup-1.md", document(note() | {"id": "KB-DUP", "status": "reviewed", "sources": ["SRC-001"]}, "# D1\n"))
        _write_lf(self.knowledge_root / "wiki/dup-2.md", document(note() | {"id": "KB-DUP", "status": "reviewed", "sources": ["SRC-001"]}, "# D2\n"))

        _make_capability(
            self.capability_root,
            "skills/s1",
            cap_id="skill.s1",
            name="s1",
            knowledge_refs=["KB-A@1", "KB-B"],
        )
        _make_capability(
            self.capability_root,
            "workflows/w1",
            cap_id="workflow.w1",
            name="w1",
            kind="workflow",
            required_dependencies=["skill.s1@0.2.0"],
        )

        before_k = self._snapshot_tree(self.knowledge_root)
        before_c = self._snapshot_tree(self.capability_root)

        result = self._run()
        kinds = {item["kind"] for item in result["findings"]}
        self.assertTrue(
            {"version_mismatch", "conflict", "duplicate_id", "deprecated_dependency", "expired_review_date", "orphan_knowledge"} <= kinds,
            kinds,
        )
        self.assertFalse(result["auto_published"])
        self.assertEqual(self._snapshot_tree(self.knowledge_root), before_k)
        self.assertEqual(self._snapshot_tree(self.capability_root), before_c)
        report_text = (self.runtime_root / result["report_path"]).read_text(encoding="utf-8")
        self.assertIn("KB-A", report_text)
        self.assertIn("KB-DUP", report_text)

    def test_dependency_cycles_detected_without_hanging(self):
        a = note() | {"id": "KB-CYC-A", "status": "reviewed", "sources": ["KB-CYC-B"], "related": []}
        b = note() | {"id": "KB-CYC-B", "status": "reviewed", "sources": ["KB-CYC-A"], "related": []}
        _write_lf(self.knowledge_root / "wiki/cyc-a.md", document(a, "# Cyc A\n"))
        _write_lf(self.knowledge_root / "wiki/cyc-b.md", document(b, "# Cyc B\n"))
        _make_capability(
            self.capability_root,
            "skills/cyc-1",
            cap_id="skill.cyc-1",
            name="cyc-1",
            required_dependencies=["skill.cyc-2@0.1.0"],
            knowledge_refs=["KB-CYC-A"],
        )
        _make_capability(
            self.capability_root,
            "skills/cyc-2",
            cap_id="skill.cyc-2",
            name="cyc-2",
            required_dependencies=["skill.cyc-1@0.1.0"],
        )

        result = self._run()
        cycles = [item for item in result["findings"] if item["kind"] == "cycle"]
        self.assertGreaterEqual(len(cycles), 2)
        self.assertTrue(any("KB-CYC-A" in item["details"]["cycle"] for item in cycles))
        self.assertTrue(any("skill.cyc-1" in item["details"]["cycle"] for item in cycles))

    def test_idempotent_reruns_produce_no_duplicate_recommendations_or_jobs(self):
        _write_lf(self.knowledge_root / "sources/src-001.md", document(note() | {"id": "SRC-001", "type": "source", "status": "verified", "sources": []}, "# Src\n"))
        _write_lf(self.knowledge_root / "wiki/w.md", document(
            note() | {"id": "KB-W", "status": "reviewed", "sources": ["SRC-001"], "related": [{"target": "SRC-MISSING", "type": "depends_on"}]},
            "# Wiki\n",
        ))
        _make_capability(self.capability_root, "skills/s", cap_id="skill.s", name="s", knowledge_refs=["KB-W"])

        first = self._run(schedule_bucket="2026-W51")
        self.assertFalse(first["idempotent_reused"])
        self.assertGreater(first["new_recommendations_count"], 0)
        report_file = self.runtime_root / first["report_path"]
        first_bytes = report_file.read_bytes()

        second = self._run(schedule_bucket="2026-W51")
        self.assertTrue(second["idempotent_reused"])
        self.assertEqual(second["job_id"], first["job_id"])
        self.assertEqual(second["new_recommendations_count"], 0)
        self.assertEqual(second["total_recommendations_count"], first["total_recommendations_count"])
        self.assertEqual(report_file.read_bytes(), first_bytes)

        with closing(sqlite3.connect(self.runtime_root / "lineage.sqlite3")) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM job_runs").fetchone()[0], 1)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM lineage_recommendations").fetchone()[0],
                first["total_recommendations_count"],
            )

    def test_report_tampering_wrong_domain_symlinks_and_secret_non_leakage(self):
        secret_canary = "SYNTHETIC_LINEAGE_SECRET_BODY_DO_NOT_LEAK"
        _write_lf(
            self.knowledge_root / "wiki/secret.md",
            document(note() | {"id": "KB-SECRET", "status": "reviewed", "sources": ["SRC-MISSING"]}, f"## Quick Knowledge\n{secret_canary}\n"),
        )
        _make_capability(self.capability_root, "skills/s", cap_id="skill.s", name="s", knowledge_refs=["KB-SECRET"])

        first = self._run(schedule_bucket="2026-W51")
        report_file = self.runtime_root / first["report_path"]
        report_bytes = report_file.read_bytes()
        self.assertNotIn(secret_canary.encode("utf-8"), report_bytes)
        self.assertNotIn(secret_canary.encode("utf-8"), (self.runtime_root / "lineage.sqlite3").read_bytes())
        self.assertNotIn(secret_canary, json.dumps(first, ensure_ascii=False))

        # Tampering with existing report file must fail closed on rerun.
        report_file.write_bytes(report_bytes + b"\nTAMPERED\n")
        with self.assertRaises(KCEError) as err:
            self._run(schedule_bucket="2026-W51")
        self.assertEqual(err.exception.code, "CONFLICT")

        # Wrong domain against existing lineage.sqlite3 must be FORBIDDEN.
        from kce_core.lineage import LineageStore
        with self.assertRaises(KCEError) as err:
            LineageStore(self.runtime_root, "other-domain")
        self.assertEqual(err.exception.code, "FORBIDDEN")

        # Unknown schema version in lineage.sqlite3 must be UNSUPPORTED.
        with closing(sqlite3.connect(self.runtime_root / "lineage.sqlite3")) as conn:
            conn.execute("PRAGMA user_version=99")
        with self.assertRaises(KCEError) as err:
            LineageStore(self.runtime_root, "demo")
        self.assertEqual(err.exception.code, "UNSUPPORTED")

        # Symlink / junction inside capability_root must be FORBIDDEN.
        link = self.capability_root / "linked"
        target = self.base / "outside"
        target.mkdir()
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(target, target_is_directory=True)
            self.addCleanup(link.unlink)
        with self.assertRaises(KCEError) as err:
            self._run(schedule_bucket="2026-W52")
        self.assertEqual(err.exception.code, "FORBIDDEN")

    def test_dirty_or_conflicted_git_refused_and_parent_git_never_inherited(self):
        # Non-git directory inside workspace repo must not inherit workspace .git!
        _write_lf(self.knowledge_root / "sources/src.md", document(note() | {"id": "SRC-1", "type": "source", "status": "verified", "sources": []}, "# Src\n"))
        _make_capability(self.capability_root, "skills/s", cap_id="skill.s", name="s", knowledge_refs=["SRC-1"])
        non_git = self._run(require_git=False)
        self.assertIsNone(non_git["knowledge_git_head"])
        self.assertEqual(non_git["git_mode"], "content-snapshot-not-git-commit")
        with self.assertRaises(KCEError) as err:
            self._run(require_git=True)
        self.assertEqual(err.exception.code, "UNAVAILABLE")

        # Real Git repo: dirty working tree must be rejected with CONFLICT.
        _init_git(self.knowledge_root)
        _init_git(self.capability_root)
        _write_lf(self.knowledge_root / "wiki/untracked.md", document(note() | {"id": "KB-UNTRACKED", "status": "reviewed"}, "# U\n"))
        with self.assertRaises(KCEError) as err:
            self._run(require_git=True)
        self.assertEqual(err.exception.code, "CONFLICT")

    async def test_a15_src_wiki_skill_workflow_git_revision_change_and_candidate_inference(self):
        src_pub = await self._publish_note(
            "inbox/src.md",
            "sources/src-001.md",
            note() | {"id": "KB-DRAFT-SRC", "type": "source", "status": "draft", "sources": ["EXT-SRC-1"]},
            "# Synthetic Source\nBaseline source v1.\n",
        )
        wiki_pub = await self._publish_note(
            "inbox/wiki.md",
            "wiki/wiki-001.md",
            note() | {
                "id": "KB-DRAFT-WIKI",
                "type": "concept",
                "status": "draft",
                "sources": [src_pub["id"]],
                "related": [{"target": src_pub["id"], "type": "derived_from", "revision": "1"}],
            },
            "## Quick Knowledge\nDerived from source.\n",
        )
        other_src = await self._publish_note(
            "inbox/other-src.md",
            "sources/src-002.md",
            note() | {"id": "KB-DRAFT-SRC-OTHER", "type": "source", "status": "draft", "sources": ["EXT-SRC-2"]},
            "# Other Source\n",
        )
        # Second wiki only mentions src_pub["id"] in prose -> candidate inferred edge!
        cand_wiki = await self._publish_note(
            "inbox/cand.md",
            "wiki/cand-001.md",
            note() | {"id": "KB-DRAFT-CAND", "type": "concept", "status": "draft", "sources": [other_src["id"]]},
            f"## Quick Knowledge\nProse mentions {src_pub['id']} without structured edge.\n",
        )
        _make_capability(
            self.capability_root,
            "skills/sql-review",
            cap_id="skill.sql-review",
            name="sql-review",
            knowledge_refs=[wiki_pub["id"]],
        )
        _make_capability(
            self.capability_root,
            "workflows/sql-audit",
            cap_id="workflow.sql-audit",
            name="sql-audit",
            kind="workflow",
            required_dependencies=["skill.sql-review@0.1.0"],
        )

        # Initialize Observatory events to verify deterministic heat ordering without blocking/leaking.
        obs_store = EventStore(self.runtime_root, "demo", create=True, clock=lambda: NOW)
        obs_store.append(dict(
            event_id="evt-001",
            request_id="req-001",
            domain="demo",
            harness="codex",
            event_type="knowledge.applied",
            asset_kind="knowledge",
            asset_id=wiki_pub["id"],
            revision="1",
            occurred_at="2026-12-18T09:00:00Z",
            evidence_kind="observed",
            result_code="ok",
        ))

        _write_lf(self.knowledge_root / "inbox/.gitignore", "*\n")
        head_k1 = _init_git(self.knowledge_root)
        head_c1 = _init_git(self.capability_root)

        run1 = self._run(schedule_bucket="2026-W51", require_git=True, observatory_store=obs_store)
        self.assertEqual(run1["knowledge_git_head"], head_k1)
        self.assertEqual(run1["capability_git_head"], head_c1)
        self.assertEqual(run1["git_mode"], "git-commit")
        self.assertEqual(run1["impacted_assets"], [])
        self.assertTrue(any(
            edge["from_id"] == cand_wiki["id"] and edge["to_id"] == src_pub["id"] and edge["confidence_kind"] == "candidate"
            for edge in run1["candidate_edges"]
        ))

        # Update SRC to revision 2 and commit to Knowledge Git.
        src_v2 = await self._publish_note(
            "inbox/src.md",
            "sources/src-001.md",
            note() | {"id": "KB-DRAFT-SRC-2", "type": "source", "status": "draft", "sources": ["EXT-SRC-1"]},
            "# Synthetic Source\nUpdated source v2.\n",
            asset_id=src_pub["id"],
            expected_revision=1,
            expected_checksum=src_pub["checksum"],
        )
        self.assertEqual(src_v2["revision"], 2)
        _git(self.knowledge_root, "add", "sources/src-001.md", ".knowledge/publications.json", ".knowledge/review-policy.json")
        _git(self.knowledge_root, "commit", "-m", "update source to rev 2")
        head_k2 = _git(self.knowledge_root, "rev-parse", "HEAD")

        before_k2 = self._snapshot_tree(self.knowledge_root)
        before_c2 = self._snapshot_tree(self.capability_root)

        run2 = self._run(schedule_bucket="2026-W51", require_git=True, observatory_store=obs_store)
        self.assertFalse(run2["idempotent_reused"])
        self.assertEqual(run2["baseline_job_id"], run1["job_id"])
        self.assertEqual(run2["knowledge_git_head"], head_k2)
        self.assertIn("sources/src-001.md", {item["path"] for item in run2["git_diff"]["knowledge"]})

        impacted_by_id = {item["id"]: item for item in run2["impacted_assets"]}
        self.assertIn(wiki_pub["id"], impacted_by_id)
        self.assertIn("skill.sql-review", impacted_by_id)
        self.assertIn("workflow.sql-audit", impacted_by_id)
        self.assertEqual(impacted_by_id[wiki_pub["id"]]["impact_basis"], "explicit")
        self.assertEqual(impacted_by_id[wiki_pub["id"]]["min_hop"], 1)
        self.assertEqual(impacted_by_id["skill.sql-review"]["impact_basis"], "explicit")
        self.assertEqual(impacted_by_id["skill.sql-review"]["min_hop"], 2)
        self.assertEqual(impacted_by_id["workflow.sql-audit"]["impact_basis"], "explicit")
        self.assertEqual(impacted_by_id["workflow.sql-audit"]["min_hop"], 3)
        self.assertIn(cand_wiki["id"], impacted_by_id)
        self.assertEqual(impacted_by_id[cand_wiki["id"]]["impact_basis"], "candidate")

        # Never auto-published or modified.
        self.assertFalse(run2["auto_published"])
        self.assertEqual(self._snapshot_tree(self.knowledge_root), before_k2)
        self.assertEqual(self._snapshot_tree(self.capability_root), before_c2)
        self.assertEqual(self.authority.status(wiki_pub["id"])["revision"], 1)

        # Rerun in same week is idempotent and creates 0 duplicate recommendations.
        run3 = self._run(schedule_bucket="2026-W51", require_git=True, observatory_store=obs_store)
        self.assertTrue(run3["idempotent_reused"])
        self.assertEqual(run3["job_id"], run2["job_id"])
        self.assertEqual(run3["new_recommendations_count"], 0)

    async def test_instant_revocation_a11_not_delayed_and_concurrent_stamp_drift_rejected(self):
        src_pub = await self._publish_note(
            "inbox/src.md",
            "sources/src-001.md",
            note() | {"id": "KB-DRAFT-SRC", "type": "source", "status": "draft", "sources": ["EXT-SRC-1"]},
            "# Source\n",
        )
        wiki_pub = await self._publish_note(
            "inbox/wiki.md",
            "wiki/wiki-001.md",
            note() | {"id": "KB-DRAFT-WIKI", "type": "concept", "status": "draft", "sources": [src_pub["id"]]},
            "## Quick Knowledge\nWiki.\n",
        )
        _make_capability(
            self.capability_root,
            "skills/s",
            cap_id="skill.s",
            name="s",
            knowledge_refs=[wiki_pub["id"]],
        )

        # Revocation executes synchronously without waiting for weekly lineage, and blocks reads immediately.
        self.authority.revoke(src_pub["id"], expected_revision=1)
        self.assertIsNone(self.authority.lookup(src_pub["id"]))
        self.assertIsNone(self.authority.lookup(wiki_pub["id"]))
        with self.assertRaises(KCEError) as err:
            await self.adapter.read(wiki_pub["id"])
        self.assertEqual(err.exception.code, "FORBIDDEN")

        # Subsequent lineage run flags revoked dependency across Wiki -> Skill.
        res = self._run(schedule_bucket="2026-W51")
        self.assertTrue(any(item["kind"] == "revoked_dependency" for item in res["findings"]))
        impacted_ids = {item["id"] for item in res["impacted_assets"]}
        self.assertTrue({wiki_pub["id"], "skill.s"} <= impacted_ids)

        # If PublicationAuthority mutates during lineage scan, commit_stamp mismatch fails closed with CONFLICT.
        from kce_core.lineage import analyzer as lineage_analyzer
        original_stamp = self.authority.commit_stamp
        calls = {"n": 0}

        def drifting_stamp(authority):
            calls["n"] += 1
            if calls["n"] >= 2:
                self.authority.revoke(wiki_pub["id"], expected_revision=1)
            return original_stamp()

        with patch.object(lineage_analyzer, "_authority_stamp", side_effect=drifting_stamp):
            with self.assertRaises(KCEError) as err:
                self._run(schedule_bucket="2026-W52")
            self.assertEqual(err.exception.code, "CONFLICT")

    def test_observatory_degradation_and_wrong_domain_rejected(self):
        _write_lf(self.knowledge_root / "sources/src.md", document(note() | {"id": "SRC-1", "type": "source", "status": "verified", "sources": []}, "# S\n"))
        _make_capability(self.capability_root, "skills/s", cap_id="skill.s", name="s", knowledge_refs=["SRC-1"])

        # Corrupt observatory DB degrades gracefully without blocking lineage report.
        (self.runtime_root / "observatory.sqlite3").write_bytes(b"NOT_A_VALID_SQLITE_DB")
        res = self._run(schedule_bucket="2026-W51")
        self.assertEqual(res["heat_status"], "unavailable")

        # Wrong-domain EventStore must fail closed with FORBIDDEN.
        other_runtime = self.base / "other-runtime"
        other_runtime.mkdir()
        other_store = EventStore(other_runtime, "other-domain", create=True, clock=lambda: NOW)
        with self.assertRaises(KCEError) as err:
            self._run(schedule_bucket="2026-W52", observatory_store=other_store)
        self.assertEqual(err.exception.code, "FORBIDDEN")

    def test_heat_ranking_and_source_ref_candidate_edge(self):
        _write_lf(self.knowledge_root / "sources/src.md", document(note() | {"id": "SRC-1", "type": "source", "status": "verified", "revision": 1, "sources": []}, "# S\n"))
        _write_lf(self.knowledge_root / "wiki/cold.md", document(note() | {"id": "KB-COLD", "status": "reviewed", "sources": ["SRC-1"]}, "# Cold\n"))
        _write_lf(self.knowledge_root / "wiki/hot.md", document(note() | {"id": "KB-HOT", "status": "reviewed", "sources": ["SRC-1"]}, "# Hot\n"))
        _make_capability(
            self.capability_root,
            "skills/ref-candidate",
            cap_id="skill.ref-candidate",
            name="ref-candidate",
            source_ref="KB-HOT",
            knowledge_refs=[],
        )

        obs = EventStore(self.runtime_root, "demo", create=True, clock=lambda: NOW)
        obs.append(dict(
            event_id="evt-hot",
            request_id="req-hot",
            domain="demo",
            harness="codex",
            event_type="knowledge.feedback",
            asset_kind="knowledge",
            asset_id="KB-HOT",
            revision="1",
            occurred_at="2026-12-18T09:00:00Z",
            evidence_kind="explicit_eval",
            result_code="useful",
        ))
        first = self._run(schedule_bucket="2026-W51", observatory_store=obs)
        self.assertTrue(any(
            edge["from_id"] == "skill.ref-candidate" and edge["to_id"] == "KB-HOT"
            and edge["provenance"] == "inferred:source_ref_match" and edge["confidence_kind"] == "candidate"
            for edge in first["candidate_edges"]
        ))

        # Bump SRC-1 revision -> KB-HOT ranks ahead of KB-COLD at equal risk & breadth, and skill.ref-candidate is candidate-impacted.
        _write_lf(self.knowledge_root / "sources/src.md", document(note() | {"id": "SRC-1", "type": "source", "status": "verified", "revision": 2, "sources": []}, "# S v2\n"))
        second = self._run(schedule_bucket="2026-W51", observatory_store=obs)
        explicit_wikis = [item for item in second["impacted_assets"] if item["id"] in {"KB-HOT", "KB-COLD"}]
        self.assertEqual([item["id"] for item in explicit_wikis], ["KB-HOT", "KB-COLD"])
        cand = next(item for item in second["impacted_assets"] if item["id"] == "skill.ref-candidate")
        self.assertEqual(cand["impact_basis"], "candidate")
        self.assertFalse(cand["causal_proof"])

    def test_cli_job_run_lineage_and_unsupported_kinds(self):
        _write_lf(self.knowledge_root / "sources/src.md", document(note() | {"id": "SRC-1", "type": "source", "status": "verified", "sources": []}, "# S\n"))
        _make_capability(self.capability_root, "skills/s", cap_id="skill.s", name="s", knowledge_refs=["SRC-1"])

        config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        config.update(domain_id="demo", knowledge_root="knowledge", capability_root="capabilities", runtime_root="runtime")
        config_path = self.base / "deployment.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "packages")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        ok = subprocess.run(
            [sys.executable, "-m", "kce_core", "job", "run", "--config", str(config_path), "--kind", "lineage", "--week", "2026-W51", "--as-of", "2026-12-18"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        payload = json.loads(ok.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["data"]["schedule_bucket"], "2026-W51")
        self.assertTrue((self.runtime_root / "reports/lineage/2026-W51.md").is_file())

        unsupported = subprocess.run(
            [sys.executable, "-m", "kce_core", "job", "run", "--config", str(config_path), "--kind", "unknown-kind"],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(unsupported.returncode, 2)
        self.assertEqual(json.loads(unsupported.stdout)["error"]["code"], "INVALID_ARGUMENT")


if __name__ == "__main__":
    unittest.main()
