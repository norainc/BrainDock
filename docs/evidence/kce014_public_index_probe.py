"""仅固定 Linux 隔离容器：公开项目 create 的实际索引微验，不修改产品。"""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, "/app/packages")
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.errors import KCEError
from kce_core.knowledge import parse_note
from kce_core.publication.authority import PublicationAuthority
from mcp import Client, StdioServerParameters, stdio_client
from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS
import yaml

DOMAIN = "kce014-public-index"


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


@asynccontextmanager
async def admin(vault, runtime):
    assert sys.platform == "linux" and os.geteuid() == 10002
    assert version("basic-memory") == "1.0.0" and version("mcp") == "2.3.0"
    cli = BasicMemoryCLI(vault, runtime, index_timeout_seconds=600)
    command, environment, home = cli._command()
    environment = {key: "" for key in DEFAULT_INHERITED_ENV_VARS} | environment
    environment.update(BASIC_MEMORY_FORCE_LOCAL="true", BASIC_MEMORY_FORCE_CLOUD="false",
                       BASIC_MEMORY_EXPLICIT_ROUTING="true")
    parameters = StdioServerParameters(command=command[0], args=[*command[1:], "mcp"],
                                      env=environment, cwd=str(home))
    with open(os.devnull, "w") as diagnostics:
        async with Client(stdio_client(parameters, errlog=diagnostics), mode="legacy",
                          read_timeout_seconds=600, cache=None) as session:
            yield PublicIndex(session, cli)


class PublicIndex:
    def __init__(self, session, cli):
        self.session, self.cli = session, cli
        self.identities = {}
        self.receipts = []

    async def index(self, name, path, *, exists):
        from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS
        assert version("basic-memory") == "1.0.0" and version("mcp") == "2.3.0"
        _, environment, _ = self.cli._command()
        policy = Path(environment["BASIC_MEMORY_CONFIG_DIR"]) / ".bmignore"
        expected = ("\n".join(sorted(DEFAULT_IGNORE_PATTERNS | {".knowledge/", "inbox/"}))+"\n").encode()
        assert policy.is_file() and not policy.is_symlink() and policy.read_bytes() == expected
        assert path.is_absolute() and path.is_dir() and path.is_relative_to(Path("/data"))
        assert path.resolve() == path
        for component in (path, *path.parents):
            assert not component.is_symlink() and not component.is_junction()
            if component == Path("/data"):
                break
        started = time.perf_counter()
        response = await asyncio.wait_for(self.session.call_tool("bm_project", dict(
            command="create", name=name, path=str(path), set_default=False, output_format="json")), 600)
        assert not response.is_error
        data = response.structured_content
        if not isinstance(data, dict):
            data = json.loads("".join(block.text for block in response.content if block.type == "text"))
        # BM1.0/FastMCP4 的实际公开 structuredContent 将联合返回值包在 result 中。
        if set(data) == {"result"} and isinstance(data["result"], dict):
            data = data["result"]
        assert set(data) == {"name", "external_id", "path", "is_default", "created", "already_exists", "indexing"}, data
        assert data["name"] == name and Path(data["path"]) == path
        assert Path(data["path"]).resolve() == path
        assert data["created"] is (not exists) and data["already_exists"] is exists
        assert isinstance(data["external_id"], str) and data["external_id"]
        assert data["indexing"]["state"] == "completed"
        identity = self.identities.setdefault(name, data["external_id"])
        assert data["external_id"] == identity
        self.receipts.append(dict(name=name, external_id=identity, existed=exists,
                                  latency_ms=(time.perf_counter()-started)*1000))
        return data

    def reader(self, project="main"):
        return BasicMemoryMCP(self.session, project=project, timeout=90)


async def main():
    base = Path("/data")
    assert not (base / "result.json").exists()
    for path in (base / "vault", base / "normalizer-home"):
        path.mkdir()
    authority = PublicationAuthority.bootstrap(base / "vault", DOMAIN)
    (base / "vault/wiki").mkdir()
    (base / "vault/inbox").mkdir()
    metadata, body = parse_note(Path("/sample.md").read_text(encoding="utf-8"))
    metadata.pop("permalink", None)
    metadata["status"] = "draft"
    draft = "---\n"+yaml.safe_dump(metadata)+"---\n"+body
    (base / "vault/inbox/probe.md").write_text(draft, encoding="utf-8")
    checks = {}
    loop = asyncio.get_running_loop()
    async with admin(base / "normalizer-home", base / "normalize-state") as normalizer:
        async with admin(base / "vault", base / "formal-state") as formal:
            # main was registered at startup; repeated create must really index it.
            await formal.index("main", base / "vault", exists=True)

            async def normalize(candidate):
                assert candidate.parent.parent == base / "vault/.knowledge/candidates"
                name = "candidate-"+candidate.parent.name
                files = list(candidate.rglob("*.md"))
                assert len(files) == 1
                preimage = files[0].read_bytes()
                (base / (candidate.parent.name+"-preimage.bin")).write_bytes(preimage)
                await normalizer.index(name, candidate, exists=False)
                payload = await normalizer.reader(name).read(files[0].relative_to(candidate).as_posix())
                assert payload["content"].encode() == files[0].read_bytes()
                save(base / (candidate.parent.name+"-normalization.json"), dict(
                    before_sha256=hashlib.sha256(preimage).hexdigest(), after_sha256=hashlib.sha256(files[0].read_bytes()).hexdigest()))

            def sync_normalize(candidate):
                # prepare runs in a worker thread; never wait on this future on the event loop.
                asyncio.run_coroutine_threadsafe(normalize(candidate), loop).result(timeout=610)

            async def index():
                await formal.index("main", base / "vault", exists=True)

            candidate = await asyncio.to_thread(authority.prepare, "inbox/probe.md", "wiki/probe.md", normalizer=sync_normalize)
            approved = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=index, backend=formal.reader())
            checks["actual-prepare-approve-active"] = approved["state"] == "active" and authority.lookup(approved["id"]) is not None
            target = base / "vault/wiki/probe.md"
            checks["actual-index-read-equals-disk"] = (await formal.reader().read("wiki/probe.md"))["content"].encode() == target.read_bytes()
            original = target.read_bytes()
            save(base / "approved.json", approved)
            (base / "original.bin").write_bytes(original)
            changed = original+b"\nPUBLIC_INDEX_EXTERNAL_CHANGE\n"
            target.write_bytes(changed)
            await index()
            checks["same-project-reindex-sees-change"] = (await formal.reader().read("wiki/probe.md"))["content"].encode() == changed
            checks["external-change-revokes-read"] = authority.lookup(approved["id"]) is None

            (base / "vault/inbox/second.md").write_text(draft.replace("KB-KCE009-", "KB-PROBE-"), encoding="utf-8")
            second = await asyncio.to_thread(authority.prepare, "inbox/second.md", "wiki/second.md", normalizer=sync_normalize)
            # 已被官方规范化的完整文档上外改正文；任意裸文本会被 BM 合法补 frontmatter，
            # 该失败现场另行保留，不能把它谎称为逐字节保留成功。
            external = (Path(second["candidate_vault"]) / "wiki/second.md").read_bytes()+b"\nPENDING_EXTERNAL_CHANGE_PRESERVED\n"
            async def edit_and_index():
                (base / "vault/wiki/second.md").write_bytes(external)
                await index()
            try:
                await authority.approve(second["candidate_id"], second["sha256"], indexer=edit_and_index, backend=formal.reader())
                checks["pending-external-edit-refused"] = False
            except KCEError as error:
                checks["pending-external-edit-refused"] = error.code == "STALE_INDEX"
            checks["pending-external-bytes-preserved"] = (base / "vault/wiki/second.md").read_bytes() == external
            checks["pending-no-active-grant"] = authority.lookup(second["id"]) is None
            state = json.loads((base / "vault/.knowledge/publications.json").read_bytes())
            checks["pending-record-really-quarantined"] = state["records"][second["id"]]["state"] == "quarantined"
            save(base / "receipts.json", dict(formal=formal.receipts, normalization=normalizer.receipts))
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), checks=checks,
                  failed=sum(not value for value in checks.values()),
                  scope="Linux no-network synthetic official public BM project create index; no model or Windows lifecycle claim")
    save(base / "result.json", result)
    print(json.dumps(result), flush=True)
    assert result["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
