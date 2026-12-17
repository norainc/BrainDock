"""批准权威使用真实临时文件与 OS 身份；不从模型参数取得审批权。"""
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_foundation import note
from test_basic_memory import FileBackend, document
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.publication import authority as publication_module
from kce_core.publication.authority import PublicationAuthority
from kce_core.publication.identity import current_principal
from kce_core.wiki import WikiService

ROOT = Path(__file__).resolve().parents[1]


class PublicationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("inbox", "wiki"):
            (self.root / name).mkdir()
        self.authority = PublicationAuthority.bootstrap(self.root, "demo")
        self.draft = self.root / "inbox/proposal.md"
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-001", "embed": False}).encode("utf-8"))
        self.backend = FileBackend(self.root)
        self.adapter = KnowledgeAdapter(self.root, "demo", self.backend, self.authority.lookup)

    def prepare(self, **kwargs):
        return self.authority.prepare("inbox/proposal.md", "wiki/published.md", normalizer=lambda vault: None, **kwargs)

    async def index(self):
        pass

    async def publish(self, candidate=None):
        candidate = candidate or self.prepare()
        return await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=self.index, backend=self.backend)

    async def rejects(self, code, awaitable):
        with self.assertRaises(KCEError) as error:
            await awaitable
        self.assertEqual(error.exception.code, code)

    def test_principal_from_os_not_environment_username(self):
        from unittest.mock import patch
        principal = current_principal("demo")
        with patch.dict("os.environ", {"USERNAME": "forged-reviewer", "USER": "forged-reviewer"}):
            self.assertEqual(current_principal("demo"), principal)
        self.assertNotEqual(principal, current_principal("other"))
        self.assertRegex(principal, r"^os-[0-9a-f]{64}$")

    async def test_unapproved_and_wrong_os_reviewer_refused(self):
        await self.rejects("FORBIDDEN", self.adapter.read("KB-DRAFT-001"))
        policy_path = self.root / ".knowledge/review-policy.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        policy["reviewers"] = ["os-" + "0" * 64]
        policy_path.write_text(json.dumps(policy), encoding="utf-8")
        with self.assertRaises(KCEError) as error:
            self.prepare()
        self.assertEqual(error.exception.code, "FORBIDDEN")
        self.assertFalse((self.root / "wiki/published.md").exists())

    async def test_publish_sources_lineage_and_grant(self):
        prepared = self.prepare()
        self.assertNotEqual(prepared["id"], "KB-DRAFT-001")
        self.assertIsNone(self.authority.lookup(prepared["id"]))
        result = await self.publish(prepared)
        self.assertEqual(result["state"], "active")
        read = await self.adapter.read(prepared["id"])
        self.assertEqual(read["revision"], 1)
        self.assertEqual(read["sources"], ["SRC-DEMO"])
        state = self.authority.status(prepared["id"])
        self.assertEqual(state["source_refs"][0]["state"], "unresolved")
        self.assertEqual(state["reviewer_ref"], current_principal("demo"))
        self.assertEqual(state["draft_id"], "KB-DRAFT-001")
        self.assertEqual((self.root / ".knowledge/candidates/.gitignore").read_bytes(), b"*\n")
        frozen_draft = self.root / ".knowledge/candidates" / prepared["candidate_id"] / "draft.md"
        self.assertEqual(hashlib.sha256(frozen_draft.read_bytes()).hexdigest(), state["draft_sha256"])

    async def test_wiki_projection_activates_with_matching_receipt_and_is_invalidated(self):
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-001", "embed": False},
            "\n## Quick Knowledge\n\nshortfinding\n\n## Detailed Wiki\n\ndetailmarker\n").encode("utf-8"))
        candidate = self.prepare()
        bundle = self.root / ".knowledge/candidates" / candidate["candidate_id"]

        async def index():
            pending = self.authority.status(candidate["id"])
            self.assertEqual(pending["state"], "pending_index")
            self.assertNotIn("wiki_projection_sha256", pending)
            self.assertFalse((bundle / "wiki-projection.json").exists())

        result = await self.authority.approve(candidate["candidate_id"], candidate["sha256"],
                                             indexer=index, backend=self.backend)
        state = self.authority.status(candidate["id"])
        checksum = state["wiki_projection_sha256"]
        path = bundle / "wiki-projection.json"
        raw = path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), checksum)
        published = json.loads(raw)
        self.assertEqual(published["binding"], dict(domain_id="demo", id=result["id"], revision=1,
            checksum=result["checksum"], access_epoch=result["access_epoch"], source_refs=state["source_refs"]))
        self.assertEqual(published["projection"]["quick"].strip(), "shortfinding")
        self.assertIn("detailmarker", published["projection"]["terms"])
        self.assertIn("detailmarker", published["projection"]["detail_only_terms"])
        self.authority.revoke(result["id"], expected_revision=1)
        revoked = self.authority.status(result["id"])
        self.assertNotIn("wiki_projection_sha256", revoked)
        self.assertIsNone(self.authority.lookup(result["id"]))
        self.assertEqual(path.read_bytes(), raw)

    async def test_wiki_projection_write_failure_cannot_activate_publication(self):
        candidate = self.prepare()
        install = publication_module.install_new

        def fail_projection(path, raw):
            if path.name == "wiki-projection.json":
                raise KCEError("UNAVAILABLE", "合成派生写入故障")
            return install(path, raw)

        with patch.object(publication_module, "install_new", side_effect=fail_projection):
            await self.rejects("UNAVAILABLE", self.publish(candidate))
        state = self.authority.status(candidate["id"])
        self.assertEqual(state["state"], "quarantined")
        self.assertNotIn("wiki_projection_sha256", state)
        self.assertIsNone(self.authority.lookup(candidate["id"]))

    async def test_wiki_projection_preserves_conflicting_sidecar_without_activating(self):
        candidate = self.prepare()
        path = self.root / ".knowledge/candidates" / candidate["candidate_id"] / "wiki-projection.json"
        original = b"different recorded content"
        path.write_bytes(original)
        await self.rejects("CONFLICT", self.publish(candidate))
        state = self.authority.status(candidate["id"])
        self.assertEqual(state["state"], "quarantined")
        self.assertNotIn("wiki_projection_sha256", state)
        self.assertEqual(path.read_bytes(), original)

    async def test_wiki_projection_write_does_not_mask_late_content_change(self):
        candidate = self.prepare()
        install = publication_module.install_new

        def change_after_projection(path, raw):
            install(path, raw)
            if path.name == "wiki-projection.json":
                target = self.root / "wiki/published.md"
                target.write_bytes(target.read_bytes() + b"\nCHANGED\n")

        with patch.object(publication_module, "install_new", side_effect=change_after_projection):
            await self.rejects("CONFLICT", self.publish(candidate))
        state = self.authority.status(candidate["id"])
        self.assertEqual(state["state"], "quarantined")
        self.assertNotIn("wiki_projection_sha256", state)
        self.assertIsNone(self.authority.lookup(candidate["id"]))

    async def test_publish_and_revise_without_an_initial_wiki_projection(self):
        metadata = note() | {"id": "KB-DRAFT-001", "embed": False}
        self.draft.write_bytes(document(metadata,
            "\n## Quick Knowledge\n\nfirst\n\n## Quick Knowledge\n\nsecond\n").encode("utf-8"))
        first = await self.publish()
        self.assertNotIn("wiki_projection_sha256", self.authority.status(first["id"]))
        self.assertEqual((await self.adapter.read(first["id"]))["checksum"], first["checksum"])
        reader = Mock(side_effect=AssertionError("legacy record tried to load a projection"))
        experimental = KnowledgeAdapter(self.root, "demo", self.backend, self.authority.lookup,
                                        projection_reader=reader)
        snapshot, projection = await experimental.read_with_projection(first["id"])
        self.assertEqual(snapshot["checksum"], first["checksum"])
        self.assertIsNone(projection)
        reader.assert_not_called()

        self.draft.write_bytes(document(metadata, "\n## Quick Knowledge\n\nrevised\n").encode("utf-8"))
        second = await self.publish(self.prepare(asset_id=first["id"], expected_revision=1,
                                                 expected_checksum=first["checksum"]))
        self.assertEqual(second["revision"], 2)
        self.assertIn("wiki_projection_sha256", self.authority.status(second["id"]))

    async def test_explicit_wiki_projection_reader_uses_existing_grants_and_checks_bytes(self):
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-001", "embed": False},
            "\n## Quick Knowledge\n\ntrustedquick\n").encode("utf-8"))
        candidate = self.prepare()
        result = await self.publish(candidate)
        lookup = Mock(wraps=self.authority.lookup)
        adapter = KnowledgeAdapter(self.root, "demo", self.backend, lookup,
                                   projection_reader=self.authority._read_wiki_projection)
        snapshot, projection = await adapter.read_with_projection(result["id"])
        self.assertEqual(lookup.call_count, 3)
        self.assertEqual(snapshot, await self.adapter.read(result["id"]))
        self.assertEqual(projection["quick"].strip(), "trustedquick")
        self.assertEqual(await WikiService(adapter).read(result["id"]),
                         await WikiService(self.adapter).read(result["id"]))

        path = self.root / ".knowledge/candidates" / candidate["candidate_id"] / "wiki-projection.json"
        original = path.read_bytes()
        path.write_bytes(original.replace(b"trustedquick", b"untrustedalt"))
        await self.rejects("UNAVAILABLE", adapter.read_with_projection(result["id"]))
        self.assertEqual(await self.adapter.read(result["id"]), snapshot)
        path.unlink()
        await self.rejects("UNAVAILABLE", adapter.read_with_projection(result["id"]))
        path.write_bytes(original)
        self.authority.revoke(result["id"], expected_revision=1)
        await self.rejects("FORBIDDEN", adapter.read_with_projection(result["id"]))

    async def test_candidate_and_original_draft_checksum_cas(self):
        prepared = self.prepare()
        path = Path(prepared["candidate_vault"]) / "wiki/published.md"
        original = path.read_bytes()
        path.write_bytes(original + b"CHANGED")
        await self.rejects("CONFLICT", self.publish(prepared))
        path.write_bytes(original)
        self.draft.write_bytes(self.draft.read_bytes() + b"CHANGED")
        await self.rejects("CONFLICT", self.publish(prepared))
        self.assertFalse((self.root / "wiki/published.md").exists())

    async def test_update_cas_and_old_file_preserved(self):
        first = await self.publish()
        old = self.root / "wiki/published.md"
        before = old.read_bytes()
        candidate = self.prepare(asset_id=first["id"], expected_revision=1, expected_checksum=first["checksum"])
        second = await self.publish(candidate)
        self.assertEqual(second["revision"], 2)
        self.assertGreater(second["access_epoch"], first["access_epoch"])
        self.assertTrue(any(path.read_bytes() == before for path in (self.root / ".knowledge/history").rglob("*.md")))
        await self.rejects("CONFLICT", self.publish(candidate))

    async def test_two_prepared_updates_only_one_can_publish(self):
        first = await self.publish()
        arguments = dict(asset_id=first["id"], expected_revision=1, expected_checksum=first["checksum"])
        one, two = self.prepare(**arguments), self.prepare(**arguments)
        outcomes = await asyncio.gather(self.publish(one), self.publish(two), return_exceptions=True)
        self.assertEqual(sum(isinstance(outcome, dict) for outcome in outcomes), 1)
        self.assertTrue(any(isinstance(outcome, KCEError) and outcome.code == "CONFLICT" for outcome in outcomes))

    async def test_failed_index_never_activates_or_restores_old_grant(self):
        first = await self.publish()
        candidate = self.prepare(asset_id=first["id"], expected_revision=1, expected_checksum=first["checksum"])
        async def failed():
            raise RuntimeError("SYNTHETIC_PRIVATE_ERROR")
        await self.rejects("UNAVAILABLE", self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=failed, backend=self.backend))
        self.assertIsNone(self.authority.lookup(first["id"]))
        self.assertEqual(self.authority.status(first["id"])["state"], "quarantined")

    async def test_index_rewrite_quarantined(self):
        candidate = self.prepare()
        async def changed_index():
            path = self.root / "wiki/published.md"
            path.write_bytes(path.read_bytes() + b"INDEX_REWRITE")
        await self.rejects("STALE_INDEX", self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=changed_index, backend=self.backend))
        self.assertIsNone(self.authority.lookup(candidate["id"]))

    async def test_revoke_during_index_cannot_be_overridden(self):
        candidate = self.prepare()
        async def revoke():
            self.authority.revoke(candidate["id"], expected_revision=1)
        await self.rejects("CONFLICT", self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=revoke, backend=self.backend))
        self.assertIsNone(self.authority.lookup(candidate["id"]))
        self.assertEqual(self.authority.status(candidate["id"])["state"], "revoked")

    async def test_revoke_in_flight_read_and_future_read(self):
        result = await self.publish()
        entered, proceed = asyncio.Event(), asyncio.Event()
        underlying = self.backend.read
        async def paused(relative):
            output = await underlying(relative)
            entered.set()
            await proceed.wait()
            return output
        self.backend.read = paused
        pending = asyncio.create_task(self.adapter.read(result["id"]))
        await entered.wait()
        self.authority.revoke(result["id"], expected_revision=1)
        proceed.set()
        await self.rejects("FORBIDDEN", pending)
        await self.rejects("FORBIDDEN", self.adapter.read(result["id"]))

    async def test_external_edit_delete_and_tombstone(self):
        result = await self.publish()
        path = self.root / "wiki/published.md"
        original = path.read_bytes()
        path.write_bytes(original + b"UNREVIEWED")
        await self.rejects("FORBIDDEN", self.adapter.read(result["id"]))
        path.write_bytes(original)
        self.authority.revoke(result["id"], expected_revision=1, delete=True)
        self.assertFalse(path.exists())
        self.assertEqual(self.authority.status(result["id"])["state"], "deleted")
        with self.assertRaises(KCEError):
            self.prepare(asset_id=result["id"], expected_revision=1, expected_checksum=result["checksum"])

    async def test_pending_state_visible_before_file_change(self):
        candidate = self.prepare()
        async def inspect():
            self.assertEqual(self.authority.status(candidate["id"])["state"], "pending_index")
            self.assertIsNone(self.authority.lookup(candidate["id"]))
        await self.authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=inspect, backend=self.backend)

    def test_state_domain_unknown_version_duplicate_keys_and_stale_lock(self):
        path = self.root / ".knowledge/publications.json"
        original = path.read_bytes()
        data = json.loads(original)
        for change in ({"domain_id": "other"}, {"version": 999}, {"access_epoch": True}):
            path.write_text(json.dumps(data | change), encoding="utf-8")
            with self.assertRaises(KCEError):
                self.authority.lookup("unknown")
        path.write_text('{"version":1,"version":1}', encoding="utf-8")
        with self.assertRaises(KCEError):
            self.authority.lookup("unknown")
        path.write_bytes(original)
        (self.root / ".knowledge/writer.lock").mkdir()
        with self.assertRaises(KCEError) as error:
            self.prepare()
        self.assertEqual(error.exception.code, "CONFLICT")

    def test_cli_has_no_actor_or_role_override(self):
        result = subprocess.run([sys.executable, "-m", "kce_core", "review", "approve", "--reviewer", "admin"], capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_separate_process_cannot_enter_held_writer_lock(self):
        from kce_core.publication.io import writer_lock
        code = "from pathlib import Path; from kce_core.publication.authority import PublicationAuthority; from kce_core.errors import KCEError; import sys\ntry:\n PublicationAuthority(Path(sys.argv[1]),'demo').prepare('inbox/proposal.md','wiki/published.md',normalizer=lambda root:None)\nexcept KCEError as error:\n print(error.code); sys.exit(error.exit_code)"
        with writer_lock(self.root):
            # 进程启动和依赖导入也计入超时，在较慢的设备上留出余量。
            result = subprocess.run([sys.executable, "-c", code, str(self.root)], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertEqual(result.stdout.strip(), b"CONFLICT")

    async def test_external_target_race_preserves_both_versions(self):
        from unittest.mock import patch
        from kce_core.publication.io import install_new
        first = await self.publish()
        before = (self.root / "wiki/published.md").read_bytes()
        candidate = self.prepare(asset_id=first["id"], expected_revision=1, expected_checksum=first["checksum"])
        def race(path, raw):
            path.write_bytes(b"SYNTHETIC_EXTERNAL_COMPETITOR")
            install_new(path, raw)
        with patch("kce_core.publication.authority.install_new", side_effect=race):
            await self.rejects("CONFLICT", self.publish(candidate))
        self.assertEqual((self.root / "wiki/published.md").read_bytes(), b"SYNTHETIC_EXTERNAL_COMPETITOR")
        self.assertTrue(any(path.read_bytes() == before for path in (self.root / ".knowledge/history").rglob("*.md")))
        self.assertIsNone(self.authority.lookup(first["id"]))

    async def test_revocation_during_observation_still_blocks_output(self):
        result = await self.publish()
        authority = self.authority
        class Collector:
            def record_read(self, identifier, revision, **kwargs):
                authority.revoke(identifier, expected_revision=revision)
        self.adapter.event_collector = Collector()
        await self.rejects("FORBIDDEN", self.adapter.read(result["id"]))

    async def test_resolved_source_revocation_invalidates_dependent_immediately(self):
        source = await self.publish()
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-002", "sources": [source["id"]], "embed": False}).encode("utf-8"))
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/dependent.md", normalizer=lambda vault: None)
        dependent = await self.publish(candidate)
        self.assertIsNotNone(self.authority.lookup(dependent["id"]))
        self.authority.revoke(source["id"], expected_revision=1)
        self.assertIsNone(self.authority.lookup(dependent["id"]))

    async def test_projected_read_rechecks_sources_after_loading_projection(self):
        source = await self.publish()
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-002", "sources": [source["id"]], "embed": False},
            "\n## Quick Knowledge\n\ndependent quick\n").encode("utf-8"))
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/dependent.md", normalizer=lambda vault: None)
        dependent = await self.publish(candidate)

        def load_then_revoke(grant):
            projection = self.authority._read_wiki_projection(grant)
            self.authority.revoke(source["id"], expected_revision=1)
            return projection

        adapter = KnowledgeAdapter(self.root, "demo", self.backend, self.authority.lookup,
                                   projection_reader=load_then_revoke)
        with self.assertRaises(KCEError) as error:
            await WikiService(adapter).read(dependent["id"])
        self.assertEqual(error.exception.code, "FORBIDDEN")

    async def test_unresolved_source_later_registered_requires_new_review(self):
        source_path = self.root / "inbox/source.md"
        source_path.write_bytes(self.draft.read_bytes())
        source = self.authority.prepare("inbox/source.md", "wiki/source.md", normalizer=lambda vault: None)
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-002", "sources": [source["id"]], "embed": False}).encode("utf-8"))
        dependent = await self.publish()
        self.assertIsNotNone(self.authority.lookup(dependent["id"]))
        await self.publish(source)
        self.assertIsNone(self.authority.lookup(dependent["id"]))
        self.authority.revoke(source["id"], expected_revision=1)
        self.assertIsNone(self.authority.lookup(dependent["id"]))

    async def test_declared_dependency_revision_must_match_resolved_version(self):
        source = await self.publish()
        update = self.prepare(asset_id=source["id"], expected_revision=1, expected_checksum=source["checksum"])
        await self.publish(update)
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-002", "embed": False,
            "related": [{"target": source["id"], "revision": "1", "type": "depends_on"}]}).encode("utf-8"))
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/dependent.md", normalizer=lambda vault: None)
        await self.rejects("CONFLICT", self.publish(candidate))

    def test_reviewer_bm_ignores_agent_writable_current_directory(self):
        import os
        untrusted = self.root / "untrusted"
        package = untrusted / "basic_memory/cli"
        package.mkdir(parents=True)
        (untrusted / "basic_memory/__init__.py").write_text("", encoding="utf-8")
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "main.py").write_text("from pathlib import Path; Path(" + repr(str(self.root / "executed-marker")) + ").write_text('executed')", encoding="utf-8")
        metadata = untrusted / "basic_memory-1.0.0.dist-info"
        metadata.mkdir()
        (metadata / "METADATA").write_text("Name: basic-memory\nVersion: 1.0.0\n", encoding="utf-8")
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(ROOT / "packages")
        code = "from pathlib import Path; from kce_core.adapters.basic_memory_cli import BasicMemoryCLI; from kce_core.errors import KCEError; import sys\ntry:\n print(BasicMemoryCLI(Path(sys.argv[1]),Path(sys.argv[1])/'state')._run('--version'))\nexcept KCEError as error:\n print(error.code)"
        result = subprocess.run([sys.executable, "-c", code, str(self.root)], cwd=untrusted, env=environment, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "executed-marker").exists())

    def test_reviewer_entrypoint_requires_isolated_python(self):
        launcher = ROOT / "scripts/kce-reviewer.py"
        result = subprocess.run([sys.executable, str(launcher), "principal"], capture_output=True)
        self.assertEqual(result.returncode, 3)
        self.assertIn(b"FORBIDDEN", result.stdout)
        import os
        import yaml
        config = yaml.safe_load((ROOT / "examples/deployment.yaml").read_text(encoding="utf-8"))
        config["domain_id"] = "demo"
        config_path = self.root / "deployment.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
        untrusted = self.root / "entry-cwd"
        untrusted.mkdir()
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(untrusted)
        result = subprocess.run([sys.executable, "-I", str(launcher), "principal", "--config", str(config_path)],
                                cwd=untrusted, env=environment, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["data"]["principal"], current_principal("demo"))

    async def test_activation_and_read_use_same_depth_budget(self):
        import copy
        published = await self.publish()
        state_path = self.root / ".knowledge/publications.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        template = state["records"][published["id"]]
        records = {}
        previous = None
        for number in range(64):
            identifier = "KB-CHAIN-" + str(number)
            sources = [previous["id"]] if previous else ["SRC-DEMO"]
            raw = document(note() | {"id": identifier, "status": "reviewed", "sources": sources}).encode("utf-8")
            relative = "wiki/chain-" + str(number) + ".md"
            (self.root / relative).write_bytes(raw)
            record = copy.deepcopy(template)
            record.update(id=identifier, relative=relative, sources=sources, sha256=hashlib.sha256(raw).hexdigest(), access_epoch=number + 1,
                source_refs=[dict(id=previous["id"], state="resolved", revision=1, sha256=previous["sha256"])] if previous else [])
            records[identifier] = record
            previous = record
        state.update(records=records, access_epoch=64)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.draft.write_bytes(document(note() | {"id": "KB-DRAFT-002", "sources": [previous["id"]], "embed": False}).encode("utf-8"))
        candidate = self.authority.prepare("inbox/proposal.md", "wiki/depth.md", normalizer=lambda vault: None)
        await self.rejects("BUDGET_EXCEEDED", self.publish(candidate))
        self.assertEqual(self.authority.status(candidate["id"])["state"], "quarantined")

    def test_candidate_directory_failure_is_structured(self):
        (self.root / ".knowledge/candidates").write_bytes(b"SYNTHETIC_PATH_BLOCKER")
        with self.assertRaises(KCEError) as error:
            self.prepare()
        self.assertEqual(error.exception.code, "UNAVAILABLE")

    async def test_delete_directory_failure_keeps_tombstone_and_original(self):
        published = await self.publish()
        path = self.root / "wiki/published.md"
        before = path.read_bytes()
        (self.root / ".knowledge/history").write_bytes(b"SYNTHETIC_PATH_BLOCKER")
        with self.assertRaises(KCEError) as error:
            self.authority.revoke(published["id"], expected_revision=1, delete=True)
        self.assertEqual(error.exception.code, "UNAVAILABLE")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.authority.status(published["id"])["state"], "deleted")
        self.assertIsNone(self.authority.lookup(published["id"]))

    async def test_shared_source_graph_is_checked_once_per_snapshot(self):
        import copy
        from unittest.mock import patch
        from kce_core.publication.authority import read_note_bytes
        published = await self.publish()
        state_path = self.root / ".knowledge/publications.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        template = state["records"][published["id"]]
        records = {}
        for number in range(10):
            identifier = "KB-DAG-" + str(number)
            source_ids = list(records) if records else ["SRC-DEMO"]
            raw = document(note() | {"id": identifier, "status": "reviewed", "sources": source_ids}).encode("utf-8")
            relative = "wiki/dag-" + str(number) + ".md"
            (self.root / relative).write_bytes(raw)
            record = copy.deepcopy(template)
            record.update(id=identifier, relative=relative, sha256=hashlib.sha256(raw).hexdigest(),
                access_epoch=number + 1, sources=source_ids, source_refs=[dict(id=item["id"], state="resolved", revision=1, sha256=item["sha256"]) for item in records.values()])
            records[identifier] = record
        state.update(records=records, access_epoch=10)
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with patch("kce_core.publication.authority.read_note_bytes", wraps=read_note_bytes) as read:
            self.assertIsNotNone(self.authority.lookup("KB-DAG-9"))
            self.assertLessEqual(read.call_count, 10)


if __name__ == "__main__":
    unittest.main()
