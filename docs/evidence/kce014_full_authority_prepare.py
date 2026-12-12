"""在隔离Linux容器中经官方PublicationAuthority准备1,000条合成批准；不运行基准。"""
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import sys

if not sys.flags.isolated:
    raise SystemExit("必须以python -I运行")

APP = Path("/app")
DATA = Path("/data")
ORIGINAL = Path("/original")
FROZEN_INPUT = Path("/frozen.json")
CAPABILITIES_SOURCE = Path("/capabilities-source")
EVIDENCE = Path("/evidence")
DOMAIN = "kce014-authority-eval"
NOTE_COUNT = 1000

sys.path.insert(0, "/app/packages")
sys.path.insert(0, "/evidence")

from kce_core.capabilities import capability_snapshot, build_registry
from kce_core.knowledge import parse_note
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce014_public_index_probe import PublicIndex, admin, save
from kce_core.harness import TOOL_SCHEMAS
import yaml


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def file_hash(path):
    return sha256(path.read_bytes())


def assert_no_links(path, stop):
    path, stop = Path(path), Path(stop)
    assert path.is_absolute() and stop.is_absolute() and path.is_relative_to(stop)
    current = path
    while True:
        assert not current.is_symlink() and not current.is_junction(), f"链接路径拒绝: {current}"
        if current == stop:
            break
        parent = current.parent
        assert parent != current
        current = parent
    assert path.resolve(strict=True) == path


def safe_tree_files(root):
    root = Path(root)
    assert root.is_dir() and not root.is_symlink() and not root.is_junction()
    files = []
    for directory, dirs, names in os.walk(root, followlinks=False):
        current = Path(directory)
        assert_no_links(current, root)
        for name in dirs + names:
            item = current / name
            assert not item.is_symlink() and not item.is_junction(), f"链接内容拒绝: {item}"
        files.extend(current / name for name in sorted(names))
    return sorted(files)


def hash_tree(root):
    root = Path(root)
    return {path.relative_to(root).as_posix(): file_hash(path) for path in safe_tree_files(root)}


def source_manifest():
    package_files = sorted((APP / "packages/kce_core").rglob("*.py"))
    schema_files = sorted((APP / "specs").rglob("*.json"))
    migration_files = sorted((APP / "migrations").rglob("*.sql"))
    fixed = [APP / "scripts/kce-mcp.py", APP / "examples/deployment.yaml",
             EVIDENCE / "kce014_public_index_probe.py",
             EVIDENCE / "kce014_full_authority_prepare.py"]
    paths = package_files + schema_files + migration_files + fixed
    assert paths and all(path.is_file() and not path.is_symlink() for path in paths)
    manifest = {path.relative_to(APP).as_posix() if path.is_relative_to(APP)
                else "docs/"+path.relative_to(EVIDENCE.parent).as_posix(): file_hash(path)
                for path in paths}
    return manifest


def validate_inputs():
    assert sys.platform == "linux" and os.geteuid() == 10002
    assert version("basic-memory") == "1.0.0"
    assert version("mcp") == "2.3.0"
    assert version("fastmcp") == "4.1.3"
    assert DATA.is_dir() and not DATA.is_symlink() and not DATA.is_junction()
    assert not list(DATA.iterdir()), "新/data volume必须为空；保留现场并停止"
    for root in (ORIGINAL, CAPABILITIES_SOURCE):
        assert root.is_dir() and not root.is_symlink() and not root.is_junction()
    assert FROZEN_INPUT.is_file() and not FROZEN_INPUT.is_symlink()
    frozen_input_raw = FROZEN_INPUT.read_bytes()
    frozen_input = json.loads(frozen_input_raw)

    original_task_path = ORIGINAL / "KCE-009-tasks.json"
    assert_no_links(original_task_path, ORIGINAL)
    raw_tasks = original_task_path.read_bytes()
    original_tasks_sha256 = sha256(raw_tasks)
    assert original_tasks_sha256 == frozen_input["tasks_sha256"]
    tasks_doc = json.loads(raw_tasks)
    tasks = tasks_doc["tasks"]
    assert isinstance(tasks, list) and len(tasks) == 33
    assert all(isinstance(row, dict) and isinstance(row.get("expected"), list) for row in tasks)

    original_notes_root = ORIGINAL / "vault/published"
    note_paths = safe_tree_files(original_notes_root)
    assert all(path.suffix.lower() == ".md" for path in note_paths)
    assert len(note_paths) == NOTE_COUNT
    frozen_notes = frozen_input["notes"]
    note_hashes = {}
    note_ids = set()
    for source in note_paths:
        relative = source.relative_to(ORIGINAL).as_posix()
        identifier = source.stem
        assert re.fullmatch(r"KB-[A-Za-z0-9][A-Za-z0-9_-]*", identifier)
        raw = source.read_bytes()
        digest = sha256(raw)
        assert frozen_notes.get(relative) == digest
        metadata, _ = parse_note(raw.decode("utf-8"))
        assert metadata.get("id") == identifier
        assert identifier not in note_ids
        note_ids.add(identifier)
        note_hashes[relative] = digest
    assert set(frozen_notes) == set(note_hashes)
    assert len(note_ids) == NOTE_COUNT
    assert all(identifier in note_ids for row in tasks for identifier in row["expected"])
    assert all(row.get("stale_expected") in note_ids for row in tasks if "stale_expected" in row)

    capability_files = safe_tree_files(CAPABILITIES_SOURCE)
    source_capability_hashes = {
        path.relative_to(CAPABILITIES_SOURCE).as_posix(): file_hash(path)
        for path in capability_files
    }
    manifest_paths = [path for path in capability_files if path.name == "capability.yaml"]
    assert len(manifest_paths) == 100
    skill_paths = [path for path in capability_files if path.name == "SKILL.md"]
    assert len(skill_paths) == 100
    for path in manifest_paths:
        manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert manifest["kind"] == "skill" and manifest["status"] == "draft"
        assert manifest["permissions"] == dict(filesystem="none", network=False, database="none")
    assert len(source_capability_hashes) > len(manifest_paths)
    build_registry(CAPABILITIES_SOURCE, domain_id=DOMAIN,
                   expected_snapshot=capability_snapshot(CAPABILITIES_SOURCE))
    return dict(frozen_input=frozen_input, frozen_input_sha256=sha256(frozen_input_raw),
        tasks=tasks, original_tasks_sha256=original_tasks_sha256,
        original_note_paths=note_paths, original_note_sha256=note_hashes, note_ids=note_ids,
        capability_files=capability_files, capability_source_sha256=source_capability_hashes)


async def main():
    started_at = datetime.now(timezone.utc).isoformat()
    inputs = validate_inputs()
    original_notes_root = ORIGINAL / "vault/published"
    code_before = source_manifest()
    data = DATA
    vault = data / "vault"
    normalizer_home = data / "normalizer-home"
    formalvault = data / "formalvault"
    for relative in ("vault/inbox", "vault/wiki", "normalizer-home", "formalvault",
                     "preimages", "capabilities", "runtime"):
        (data / relative).mkdir(parents=True, exist_ok=False)

    authority = PublicationAuthority.bootstrap(vault, DOMAIN)
    id_mapping, approvals = {}, {}
    publication_summaries = []
    loop = asyncio.get_running_loop()

    # normalizer-home 与 formalvault 使用独立 Basic Memory HOME、配置及 MCP 会话。
    async with AsyncExitStack() as stack:
        normalizer = await stack.enter_async_context(admin(normalizer_home, normalizer_home))
        formal = await stack.enter_async_context(admin(vault, formalvault))
        assert isinstance(normalizer, PublicIndex) and isinstance(formal, PublicIndex)
        await formal.index("main", vault, exists=True)

        async def normalize_candidate(candidate_vault):
            candidate_vault = Path(candidate_vault)
            candidate_id = candidate_vault.parent.name
            candidate_root = vault / ".knowledge/candidates"
            assert re.fullmatch(r"[0-9a-f]{32}", candidate_id)
            assert candidate_vault == candidate_root / candidate_id / "vault"
            assert_no_links(candidate_vault, data)
            candidate_files = safe_tree_files(candidate_vault)
            assert len(candidate_files) == 1 and candidate_files[0].suffix.lower() == ".md"
            candidate_file = candidate_files[0]
            raw_candidate = candidate_file.read_bytes()
            preimage = data / "preimages" / f"{candidate_id}.bin"
            with preimage.open("xb") as file:
                file.write(raw_candidate)
            project_name = "candidate-" + candidate_id
            await normalizer.index(project_name, candidate_vault, exists=False)
            readback = await normalizer.reader(project_name).read(candidate_file.relative_to(candidate_vault).as_posix())
            assert readback["content"].encode("utf-8") == candidate_file.read_bytes()
            assert file_hash(preimage) == sha256(raw_candidate)

        def sync_normalize(candidate_vault):
            future = asyncio.run_coroutine_threadsafe(normalize_candidate(candidate_vault), loop)
            try:
                future.result(timeout=700)
            except TimeoutError:
                future.cancel()
                raise

        async def index_formal():
            await formal.index("main", vault, exists=True)

        source_by_id = {path.stem: path for path in inputs["original_note_paths"]}
        for index, original_id in enumerate(sorted(inputs["note_ids"]), start=1):
            source = source_by_id[original_id]
            source_relative = source.relative_to(ORIGINAL).as_posix()
            original_raw = source.read_bytes()
            original_sha256 = sha256(original_raw)
            assert original_sha256 == inputs["original_note_sha256"][source_relative]
            metadata, body = parse_note(original_raw.decode("utf-8"))
            draft_metadata = dict(metadata)
            draft_metadata.pop("permalink", None)
            draft_metadata["status"] = "draft"
            draft = "---\n" + yaml.safe_dump(draft_metadata, allow_unicode=True, sort_keys=False) + "---\n" + body
            parsed_draft_metadata, parsed_draft_body = parse_note(draft)
            assert parsed_draft_metadata == draft_metadata and parsed_draft_body == body
            inbox_relative = f"inbox/{original_id}.md"
            inbox_path = vault / inbox_relative
            with inbox_path.open("xb") as file:
                file.write(draft.encode("utf-8"))

            target_relative = f"wiki/{original_id}.md"
            candidate = await asyncio.to_thread(authority.prepare, inbox_relative, target_relative,
                                                normalizer=sync_normalize)
            approved = await authority.approve(candidate["candidate_id"], candidate["sha256"],
                                               indexer=index_formal, backend=formal.reader())
            target = vault / target_relative
            assert_no_links(target, data)
            formal_raw = target.read_bytes()
            formal_sha256 = sha256(formal_raw)
            assert approved["state"] == "active"
            assert approved["checksum"] == formal_sha256 == candidate["sha256"]
            assert authority.lookup(approved["id"]) is not None
            formal_read = await formal.reader().read(target_relative)
            assert formal_read["content"].encode("utf-8") == formal_raw
            final_metadata, final_body = parse_note(formal_raw.decode("utf-8"))
            assert final_body == body
            assert final_metadata.get("id") == approved["id"]
            for key, value in metadata.items():
                if key not in {"id", "permalink", "status", "revision", "updated_at", "embed"}:
                    assert final_metadata.get(key) == value

            id_mapping[original_id] = approved["id"]
            approvals[original_id] = approved
            candidate_id = candidate["candidate_id"]
            preimage_path = data / "preimages" / f"{candidate_id}.bin"
            save(data / f"publication-{index:04d}.json", dict(
                original_id=original_id,
                original_note_sha256=original_sha256,
                candidate=candidate,
                candidate_preimage_sha256=file_hash(preimage_path),
                approved=approved,
                formal_sha256=formal_sha256,
            ))
            publication_summaries.append(dict(original_id=original_id, id=approved["id"],
                revision=approved["revision"], checksum=formal_sha256, state=approved["state"]))
            if index % 10 == 0 or index == NOTE_COUNT:
                print(json.dumps(dict(stage="official-publication", completed=index, total=NOTE_COUNT)), flush=True)

    assert len(id_mapping) == NOTE_COUNT and len(set(id_mapping.values())) == NOTE_COUNT
    assert len(approvals) == NOTE_COUNT
    formal_paths = sorted((vault / "wiki").glob("*.md"))
    assert len(formal_paths) == NOTE_COUNT
    assert len(list((vault / "inbox").glob("*.md"))) == NOTE_COUNT
    assert len(list((data / "preimages").glob("*.bin"))) == NOTE_COUNT
    state = json.loads((vault / ".knowledge/publications.json").read_bytes())
    assert state["domain_id"] == DOMAIN and len(state["records"]) == NOTE_COUNT
    assert all(record["state"] == "active" for record in state["records"].values())
    for original_id, approved in approvals.items():
        grant = authority.lookup(approved["id"])
        assert grant is not None and grant.id == approved["id"] and grant.revision == 1

    # 100份已验证draft能力按逐文件字节复制；不执行或批准。
    capabilities_root = data / "capabilities"
    for source in inputs["capability_files"]:
        relative = source.relative_to(CAPABILITIES_SOURCE)
        target = capabilities_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(source.read_bytes())
    copied_capability_sha256 = hash_tree(capabilities_root)
    assert copied_capability_sha256 == inputs["capability_source_sha256"]
    capability_content_sha256 = capability_snapshot(capabilities_root)

    # 33任务只替换原ID为官方UUID映射；其余字段、标签、查询和事实不改。
    mapped_tasks = []
    for task in inputs["tasks"]:
        row = dict(task)
        row["expected"] = [id_mapping[identifier] for identifier in task["expected"]]
        if "stale_expected" in task:
            row["stale_expected"] = id_mapping[task["stale_expected"]]
        mapped_tasks.append(row)
    mapped_task_path = data / "tasks.json"
    save(mapped_task_path, dict(original_tasks_sha256=inputs["original_tasks_sha256"],
        tasks=mapped_tasks, id_mapping=id_mapping))
    mapped_tasks_sha256 = file_hash(mapped_task_path)

    # 与已存在 authority_eval 协议一致：100合成heat事件，域外模型/网络均未启用。
    store = EventStore(data / "runtime", DOMAIN, create=True)
    occurred_at = datetime.now(timezone.utc).isoformat()
    event_count = 0
    for note_index in range(1, 21):
        repetitions = 8 if note_index <= 10 else 2
        original_id = f"KB-KCE009-{note_index:04d}"
        assert original_id in id_mapping
        for serial in range(repetitions):
            event_count += 1
            store.append(dict(
                event_id=f"evt-authority-{event_count:04d}",
                request_id=f"req-authority-{event_count:04d}",
                domain=DOMAIN,
                harness="synthetic-evaluation",
                event_type="knowledge.applied",
                asset_kind="knowledge",
                asset_id=id_mapping[original_id],
                revision="1",
                occurred_at=occurred_at,
                evidence_kind="observed",
                result_code="ok",
            ))
    assert event_count == 100
    seed_events = store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")
    assert len(seed_events) == 100
    save(data / "seed-events.json", seed_events)
    seed_backup = store.backup("seed-events-backup.sqlite3")

    deployment = yaml.safe_load((APP / "examples/deployment.yaml").read_text(encoding="utf-8"))
    deployment.update(domain_id=DOMAIN, knowledge_root="vault", capability_root="capabilities", runtime_root="runtime")
    deployment.setdefault("network", {})["allowed_model_providers"] = ["openai"]
    deployment_path = data / "deployment.yaml"
    with deployment_path.open("x", encoding="utf-8", newline="\n") as file:
        yaml.safe_dump(deployment, file, allow_unicode=True, sort_keys=False)
    capability_policy = dict(
        domain_id=DOMAIN,
        harness="codex",
        harness_version="sdk-fixture-2.3.0",
        model_provider=None,
        allowed_model_providers=["openai"],
        permissions=dict(filesystem="none", network=False, database="none"),
        approved_capabilities={},
        allowed_licenses=["MIT"],
        access_epoch=1,
    )
    harness_policy = dict(
        version=1,
        domain_id=DOMAIN,
        harness="codex",
        harness_version="sdk-fixture-2.3.0",
        model_provider=None,
        allowed_tools=list(TOOL_SCHEMAS),
        access_epoch=1,
        capture_scope="public",
        capability_source_sha256=capability_content_sha256,
        capability_policy=capability_policy,
    )
    save(data / "deployment.harness.json", harness_policy)

    # 最终复核原输入仍未变化，并绑定1,000份正式文件、批准、控制区和版本。
    assert sha256(FROZEN_INPUT.read_bytes()) == inputs["frozen_input_sha256"]
    assert sha256((ORIGINAL / "KCE-009-tasks.json").read_bytes()) == inputs["original_tasks_sha256"]
    current_original_notes = {f"vault/published/{name}": digest
                              for name, digest in hash_tree(original_notes_root).items()}
    assert current_original_notes == inputs["original_note_sha256"]
    assert hash_tree(CAPABILITIES_SOURCE) == inputs["capability_source_sha256"]
    dataset_sha256 = {f"vault/wiki/{relative}": digest
                      for relative, digest in hash_tree(vault / "wiki").items()}
    assert len(dataset_sha256) == NOTE_COUNT
    knowledge_control_sha256 = hash_tree(vault / ".knowledge")
    assert len(knowledge_control_sha256) > NOTE_COUNT
    assert len(state["records"]) == NOTE_COUNT
    assert all(authority.lookup(record["id"]) is not None for record in state["records"].values())
    assert len(publication_summaries) == NOTE_COUNT

    versions = dict(
        python=sys.version,
        platform=platform.platform(),
        basic_memory=version("basic-memory"),
        mcp=version("mcp"),
        fastmcp=version("fastmcp"),
        pyyaml=version("PyYAML"),
    )
    code_after = source_manifest()
    assert code_before == code_after
    finished_at = datetime.now(timezone.utc).isoformat()
    frozen_output = dict(
        prepared_at_start=started_at,
        prepared_at_complete=finished_at,
        domain_id=DOMAIN,
        fixture=str(data),
        dataset=dataset_sha256,
        approvals=approvals,
        id_mapping=id_mapping,
        original_tasks_sha256=inputs["original_tasks_sha256"],
        tasks_sha256=mapped_tasks_sha256,
        original_notes_sha256=inputs["original_note_sha256"],
        frozen_input_sha256=inputs["frozen_input_sha256"],
        capability_source_sha256=inputs["capability_source_sha256"],
        capability_sha256=copied_capability_sha256,
        capability_snapshot=capability_content_sha256,
        knowledge_control_sha256=knowledge_control_sha256,
        publication_count=len(approvals),
        active_count=len(state["records"]),
        note_count=len(dataset_sha256),
        capability_count=100,
        heat_events=event_count,
        seed_events_sha256=file_hash(data / "seed-events.json"),
        seed_backup_relative=seed_backup.relative_to(data).as_posix(),
        seed_backup_sha256=file_hash(seed_backup),
        deployment_control_sha256={name: file_hash(data / name) for name in ("deployment.yaml", "deployment.harness.json")},
        publication_summaries=publication_summaries,
        versions=versions,
        source_sha256=code_before,
        source_unchanged=True,
        scope="1,000份合成知识均经官方prepare/approve、公开索引和BM实际读回；不运行基准，不代表真人审核/生产身份认证",
    )
    save(data / "frozen.json", frozen_output)
    print(json.dumps(dict(stage="prepared", completed=len(approvals), total=NOTE_COUNT,
                          active=len(state["records"]), frozen_sha256=file_hash(data / "frozen.json"))), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
