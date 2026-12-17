"""受信夹具检验真实内容一致性；普通 CI 不启动 BM 或联网。"""
import asyncio
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from test_foundation import note
import yaml

from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter, ReadGrant, parse_note, validate_knowledge
from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.reconciliation import reconcile, require_clean_git

ROOT = Path(__file__).resolve().parents[1]


def document(metadata, body="\n# Synthetic note\n\nSYNTHETIC_CONTENT\n"):
    return "---\n" + yaml.safe_dump(metadata, allow_unicode=True) + "---\n" + body


class FileBackend:
    """仅模拟外部系统行为，允许注入污染/未落盘/撤权等实际失败。"""
    def __init__(self, root):
        self.root, self.calls = root, []
        self.poison = None
        self.persist = True
        self.after_read = None
        self.after_create = None

    async def read(self, relative):
        self.calls.append(("read", relative))
        raw = (self.root / relative).read_bytes()
        result = {"content": raw.decode("utf-8"), "checksum": hashlib.sha256(raw).hexdigest()}
        if self.poison is not None:
            result.update(self.poison)
        if self.after_read:
            self.after_read()
        return result

    async def create(self, relative, content):
        self.calls.append(("create", relative))
        if self.persist:
            (self.root / relative).write_bytes(content.encode("utf-8"))
        if self.after_create:
            self.after_create()


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "wiki").mkdir()
        (self.root / "inbox").mkdir()
        self.path = self.root / "wiki/reviewed.md"
        self.path.write_bytes(document(note() | {"status": "verified", "embed": False}).encode("utf-8"))
        self.grant = ReadGrant(domain_id="test", id="KB-TEST-001", relative="wiki/reviewed.md",
                               revision=1, sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(),
                               access_epoch=1, reviewer_id="synthetic-reviewer")
        self.backend = FileBackend(self.root)
        self.adapter = KnowledgeAdapter(self.root, "test", self.backend,
                                        lambda identifier: self.grant if identifier == "KB-TEST-001" else None,
                                        materialization_timeout=0.03)

    async def rejected(self, code, awaitable):
        with self.assertRaises(KCEError) as error:
            await awaitable
        self.assertEqual(error.exception.code, code)

    async def test_no_grant_or_wrong_domain_never_calls_backend(self):
        await self.rejected("FORBIDDEN", self.adapter.read("unknown"))
        self.grant = replace(self.grant, domain_id="other")
        await self.rejected("FORBIDDEN", self.adapter.read("KB-TEST-001"))
        self.assertEqual(self.backend.calls, [])

    async def test_actual_poison_even_with_forged_checksum_denied(self):
        self.backend.poison = {"content": "POISON_SECRET", "checksum": self.grant.sha256}
        await self.rejected("STALE_INDEX", self.adapter.read("KB-TEST-001"))

    async def test_authority_change_and_deleted_file_denied_before_backend(self):
        self.path.write_bytes(self.path.read_bytes() + b"EXTERNAL_EDIT")
        await self.rejected("STALE_INDEX", self.adapter.read("KB-TEST-001"))
        self.path.unlink()
        await self.rejected("FORBIDDEN", self.adapter.read("KB-TEST-001"))
        self.assertEqual(self.backend.calls, [])

    async def test_revocation_during_backend_read_denied(self):
        self.backend.after_read = lambda: setattr(self, "grant", None)
        await self.rejected("FORBIDDEN", self.adapter.read("KB-TEST-001"))

    async def test_epoch_change_during_read_denied(self):
        self.backend.after_read = lambda: setattr(self, "grant", replace(self.grant, access_epoch=2))
        await self.rejected("STALE_INDEX", self.adapter.read("KB-TEST-001"))

    async def test_authority_change_during_backend_read_denied(self):
        self.backend.after_read = lambda: self.path.write_bytes(self.path.read_bytes() + b"CHANGED")
        await self.rejected("STALE_INDEX", self.adapter.read("KB-TEST-001"))

    async def test_valid_read_and_next_call_rechecks_review(self):
        result = await self.adapter.read("KB-TEST-001")
        self.assertEqual(result["id"], "KB-TEST-001")
        self.assertEqual(result["checksum"], self.grant.sha256)
        self.assertIn("SYNTHETIC_CONTENT", result["content"])
        self.grant = None
        await self.rejected("FORBIDDEN", self.adapter.read("KB-TEST-001"))

    async def test_read_reuses_sources_from_validated_authority(self):
        with (patch("kce_core.knowledge.parse_note", wraps=parse_note) as parse,
              patch("kce_core.knowledge.validate_knowledge", wraps=validate_knowledge) as validate):
            result = await self.adapter.read("KB-TEST-001")
        self.assertEqual(result["sources"], note()["sources"])
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(validate.call_count, 3)  # 读前、BM 后、输出前仍按当前 Schema 各核验一次。

    async def test_read_revalidates_changed_schema_with_identical_markdown(self):
        specs = self.root / "test-specs"
        specs.mkdir()
        target = specs / "knowledge.schema.json"
        raw_schema = (ROOT / "specs/knowledge.schema.json").read_bytes()
        target.write_bytes(raw_schema)
        body_before = self.path.read_bytes()

        def tighten_schema():
            schema = json.loads(raw_schema)
            schema["required"].append("new_required_field")
            target.write_text(json.dumps(schema), encoding="utf-8")

        self.backend.after_read = tighten_schema
        with patch("kce_core.validation.SPEC_ROOT", specs):
            await self.rejected("INVALID_ARGUMENT", self.adapter.read("KB-TEST-001"))
        self.assertEqual(self.path.read_bytes(), body_before)

    async def test_write_admission_precedes_any_backend_call(self):
        cases = [("wiki/reviewed.md", note()), ("../escape.md", note()),
                 ("inbox/a.md", note() | {"status": "verified"}),
                 ("inbox/a.md", note() | {"sources": []}),
                 ("inbox/a.md", note() | {"permalink": "wiki/reviewed"}),
                 ("inbox/a.md", note() | {"embed": True}),
                 ("inbox/a.md", note())]
        for relative, metadata in cases:
            with self.subTest(relative=relative, metadata=metadata):
                with self.assertRaises(KCEError):
                    await self.adapter.create_draft(relative, document(metadata))
        self.assertEqual(self.backend.calls, [])

    async def test_invalid_unicode_rejected_before_backend(self):
        await self.rejected("INVALID_ARGUMENT", self.adapter.create_draft("inbox/new.md", "\ud800"))
        self.assertEqual(self.backend.calls, [])

    async def test_create_only_and_persisted_readback(self):
        content = document(note() | {"id": "KB-DRAFT"})
        result = await self.adapter.create_draft("inbox/new.md", content)
        self.assertEqual(result["state"], "persisted")
        self.assertEqual(result["id"], "KB-DRAFT")
        self.assertTrue(result["normalized"])
        self.assertTrue((self.root / "inbox/new.md").is_file())
        count = len(self.backend.calls)
        await self.rejected("CONFLICT", self.adapter.create_draft("inbox/new.md", content))
        self.assertEqual(len(self.backend.calls), count)

    async def test_accepted_without_materialization_is_not_success(self):
        self.backend.persist = False
        await self.rejected("UNAVAILABLE", self.adapter.create_draft("inbox/new.md", document(note() | {"id": "KB-DRAFT"})))
        self.assertEqual(self.backend.calls, [("create", "inbox/new.md")])

    async def test_persisted_metadata_and_body_must_match_submission(self):
        def mutate():
            path = self.root / "inbox/new.md"
            path.write_bytes(path.read_bytes().replace(b"SYNTHETIC_CONTENT", b"UNREVIEWED_BODY"))
        self.backend.after_create = mutate
        await self.rejected("STALE_INDEX", self.adapter.create_draft("inbox/new.md", document(note() | {"id": "KB-DRAFT"})))

    async def test_linked_draft_directory_denied_before_backend(self):
        link = self.root / "inbox/link"
        try:
            link.symlink_to(self.root / "wiki", target_is_directory=True)
        except OSError:
            import subprocess
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.root / "wiki")], capture_output=True)
            self.assertEqual(result.returncode, 0)
        self.addCleanup(link.rmdir if __import__('os').name == "nt" else link.unlink)
        await self.rejected("FORBIDDEN", self.adapter.create_draft("inbox/link/new.md", document(note() | {"id": "KB-DRAFT"})))
        self.assertEqual(self.backend.calls, [])

    async def test_incomplete_directory_scan_fails_closed(self):
        with patch("os.scandir", side_effect=PermissionError("synthetic denied")):
            await self.rejected("UNAVAILABLE", self.adapter.create_draft("inbox/new.md", document(note() | {"id": "KB-DRAFT"})))
        self.assertEqual(self.backend.calls, [])

    async def test_persisted_embedding_must_remain_disabled(self):
        def mutate():
            path = self.root / "inbox/new.md"
            path.write_bytes(path.read_bytes().replace(b"embed: false", b"embed: true"))
        self.backend.after_create = mutate
        await self.rejected("STALE_INDEX", self.adapter.create_draft("inbox/new.md", document(note() | {"id": "KB-DRAFT"})))

    async def test_normalized_inbox_path_cannot_be_published_grant(self):
        target = self.root / "inbox/reviewed.md"
        target.write_bytes(self.path.read_bytes())
        self.grant = replace(self.grant, relative="./inbox/reviewed.md")
        await self.rejected("FORBIDDEN", self.adapter.read("KB-TEST-001"))
        self.assertEqual(self.backend.calls, [])

    async def test_reconcile_preserves_and_reports_index_rewrite(self):
        async def rewrite():
            self.path.write_bytes(self.path.read_bytes() + b"REWRITTEN")
        await self.rejected("CONFLICT", reconcile(self.root, rewrite))
        self.assertTrue(self.path.read_bytes().endswith(b"REWRITTEN"))

    async def test_reconcile_unchanged_files(self):
        async def index():
            pass
        result = await reconcile(self.root, index)
        self.assertEqual(result["state"], "indexed")
        self.assertEqual(result["note_count"], 1)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_transport_exception_and_timeout_are_unavailable(self):
        class Session:
            async def call_tool(self, name, arguments):
                raise RuntimeError("RAW_PRIVATE_BACKEND_DETAIL")
        with self.assertRaises(KCEError) as error:
            await BasicMemoryMCP(Session(), project="main").read("wiki/a.md")
        self.assertEqual(error.exception.code, "UNAVAILABLE")
        self.assertNotIn("RAW_PRIVATE", str(error.exception))
        class Slow:
            async def call_tool(self, name, arguments):
                await asyncio.sleep(1)
        with self.assertRaises(KCEError) as error:
            await BasicMemoryMCP(Slow(), project="main", timeout=0.001).create("inbox/a.md", "synthetic")
        self.assertEqual(error.exception.code, "UNAVAILABLE")

    async def test_fixed_project_and_json_tool_mapping(self):
        class Session:
            calls = []
            async def call_tool(self, name, arguments):
                self.calls.append((name, arguments))
                return SimpleNamespace(is_error=False, structured_content={"content": "test", "checksum": "a" * 64}, content=[])
        session = Session()
        backend = BasicMemoryMCP(session, project="main")
        self.assertEqual((await backend.read("wiki/a.md"))["content"], "test")
        await backend.create("inbox/a.md", "synthetic")
        self.assertEqual([name for name, _ in session.calls], ["bm_read", "bm_write"])
        self.assertEqual(session.calls[1][1]["overwrite"], False)
        self.assertTrue(all(arguments["project"] == "main" for _, arguments in session.calls))

    async def test_refused_malformed_or_exception_sanitized(self):
        class Session:
            async def call_tool(self, name, arguments):
                return self.response
        for response in (SimpleNamespace(is_error=True, content=[], structured_content={"secret": "RAW_SECRET"}),
                         SimpleNamespace(is_error=False, content=[], structured_content=None)):
            session = Session()
            session.response = response
            with self.assertRaises(KCEError) as error:
                await BasicMemoryMCP(session, project="main").read("wiki/a.md")
            self.assertNotIn("RAW_SECRET", str(error.exception))


class GitTests(unittest.TestCase):
    def test_non_repository_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KCEError) as error:
                require_clean_git(Path(directory))
            self.assertEqual(error.exception.code, "UNAVAILABLE")


class RecoveryIndexBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_trusted_recovery_index_budget_does_not_extend_reads(self):
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root=Path(directory);(root/"vault").mkdir()
            backend=BasicMemoryCLI(root/"vault",root/"state",index_timeout_seconds=600)
            response=SimpleNamespace(returncode=0,stdout='{"content":"synthetic","checksum":"synthetic"}')
            with patch("kce_core.adapters.basic_memory_cli.subprocess.run",return_value=response) as run:
                await backend.index()
                self.assertEqual(run.call_args.kwargs["timeout"],600)
                await backend.read("wiki/note.md")
                self.assertEqual(run.call_args.kwargs["timeout"],90)

    async def test_recovery_index_budget_is_bounded_and_not_boolean(self):
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        for value in (True,0,901,"600"):
            with self.subTest(value=value):
                with self.assertRaises(KCEError) as error:
                    BasicMemoryCLI(ROOT,ROOT,index_timeout_seconds=value)
                self.assertEqual(error.exception.code,"INVALID_ARGUMENT")


class PersistentConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_child_closes_on_normal_exit_and_cancellation(self):
        import sys
        from contextlib import suppress
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        import mcp.client.stdio as transport
        spawn = transport._create_platform_compatible_process
        for cancel in (False, True):
            with self.subTest(cancel=cancel), tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
                backend = BasicMemoryCLI(Path(directory), Path(directory) / "state")
                _, environment, home = backend._command()
                command = [sys.executable, "-I", "-c",
                    "import asyncio;from mcp.server import MCPServer;asyncio.run(MCPServer('synthetic').run_stdio_async())"]
                children = []
                ready = asyncio.Event()
                async def capture(**options):
                    child = await spawn(**options)
                    children.append(child)
                    return child
                async def service():
                    async with backend.connect():
                        ready.set()
                        if cancel:
                            await asyncio.Event().wait()
                with patch.object(backend, "_command", return_value=(command, environment, home)), patch.object(
                        transport, "_create_platform_compatible_process", capture):
                    task = asyncio.create_task(service())
                    await asyncio.wait_for(ready.wait(), 20)
                    if cancel:
                        task.cancel()
                    with suppress(asyncio.CancelledError):
                        await asyncio.wait_for(task, 10)
                self.assertEqual(len(children), 1)
                self.assertIsNotNone(children[0].returncode)

    async def test_stdio_spawn_does_not_inherit_host_identity_values(self):
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            backend = BasicMemoryCLI(Path(directory), Path(directory) / "state")
            spawn = AsyncMock(side_effect=OSError("synthetic spawn stopped"))
            with patch.dict("os.environ", {"HOMEPATH": "SYNTHETIC_HOST_HOME", "USERNAME": "SYNTHETIC_HOST_USER",
                                          "LOGNAME": "SYNTHETIC_HOST_USER", "SHELL": "SYNTHETIC_HOST_SHELL"}):
                with patch("mcp.client.stdio._create_platform_compatible_process", spawn):
                    with self.assertRaises(KCEError):
                        async with backend.connect():
                            self.fail("失败不得进入服务")
            self.assertEqual(spawn.call_count, 1)
            self.assertFalse(any(str(value).startswith("SYNTHETIC_HOST_") for value in spawn.call_args.kwargs["env"].values()))

    async def test_real_failed_child_stderr_does_not_escape(self):
        import subprocess
        import sys
        code = """import asyncio,sys,tempfile
from pathlib import Path
from unittest.mock import patch
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
async def main():
    with tempfile.TemporaryDirectory() as directory:
        command=[sys.executable,'-I','-c',\"import sys;print('SYNTHETIC_BM_PRIVATE_STDERR_SENTINEL',file=sys.stderr);sys.exit(1)\"]
        backend=BasicMemoryCLI(Path(directory),Path(directory)/'state')
        with patch.object(backend,'_command',return_value=(command,{},Path(directory))):
            try:
                async with backend.connect(): pass
            except Exception: print('SANITIZED_FAILURE')
asyncio.run(main())
"""
        result = await asyncio.to_thread(subprocess.run, [sys.executable, "-c", code],
            cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SANITIZED_FAILURE", result.stdout)
        self.assertNotIn("SYNTHETIC_BM_PRIVATE_STDERR_SENTINEL", result.stdout + result.stderr)

    async def test_connection_reuses_one_fixed_isolated_process_and_closes(self):
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        calls = []
        class Client:
            def __init__(self, parameters, **options):
                calls.append((parameters, options))
                self.closed = False
            async def __aenter__(self):
                return self
            async def __aexit__(self, *exc):
                self.closed = True
            async def call_tool(self, name, arguments):
                self_test.assertEqual(name, "bm_read")
                self_test.assertEqual(arguments["project"], "main")
                return SimpleNamespace(is_error=False, structured_content=dict(content="synthetic", checksum="hash"))
        self_test = self
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            root = Path(directory)
            backend = BasicMemoryCLI(root / "vault", root / "state")
            (root / "vault").mkdir()
            with patch("mcp.Client", Client), patch("mcp.stdio_client", side_effect=lambda parameters, **options: parameters):
                async with backend.connect() as connected:
                    for _ in range(3):
                        self.assertEqual((await connected.read("wiki/note.md"))["content"], "synthetic")
                    self.assertFalse(connected._session.closed)
                self.assertTrue(connected._session.closed)
            self.assertEqual(len(calls), 1)
            parameters, options = calls[0]
            self.assertEqual(parameters.args[:3], ["-I", "-X", "utf8"])
            self.assertEqual(parameters.args[-3:], ["mcp", "--project", "main"])
            self.assertEqual(parameters.cwd, str(root / "state/profile-v1/home"))
            self.assertEqual(parameters.env["BASIC_MEMORY_HOME"], str(root / "vault"))
            self.assertEqual(parameters.env["BASIC_MEMORY_AUTO_UPDATE"], "false")
            self.assertEqual(options["read_timeout_seconds"], 90)

    async def test_connection_start_failure_is_sanitized_and_never_retried(self):
        from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
        with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as directory:
            backend = BasicMemoryCLI(Path(directory), Path(directory) / "state")
            with patch("mcp.Client", side_effect=RuntimeError("PRIVATE_PROCESS_DETAIL")) as start:
                with self.assertRaises(KCEError) as error:
                    async with backend.connect():
                        self.fail("启动失败不能进入服务")
                self.assertEqual(error.exception.code, "UNAVAILABLE")
                self.assertNotIn("PRIVATE_PROCESS_DETAIL", str(error.exception))
                self.assertEqual(start.call_count, 1)
