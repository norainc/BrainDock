"""停稳的同域合成评测夹具导入全新目录；不是产品灾备激活入口。"""
import asyncio
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core._compat import is_junction
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.capabilities import capability_snapshot
from kce_core.observatory.store import EventStore
from kce_core.publication.authority import PublicationAuthority
from kce_core.publication.io import strict_json


def digest(path):
    checked(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(path):
    path = Path(path)
    assert path.is_absolute() and ".." not in path.parts
    for component in (path, *path.parents):
        assert not component.is_symlink() and not is_junction(component)
    assert path.resolve(strict=True) == path
    return path


def relative(value):
    assert isinstance(value, str) and value and "\\" not in value
    path = PurePosixPath(value)
    assert not path.is_absolute() and not PureWindowsPath(value).drive and ".." not in path.parts
    assert path.as_posix() == value and value != "."
    return value


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def files(root):
    checked(root)
    result = {}
    pending = [root]
    while pending:
        for path in sorted(pending.pop().iterdir()):
            checked(path)
            if path.is_file():
                result[path.relative_to(root).as_posix()] = digest(path)
            else:
                assert path.is_dir()
                pending.append(path)
    return result


def check_preparation_revision(verified, historical_manifest=None):
    """旧准备版本须由实际源码ZIP证明；不解压/执行旧代码，不称其等于当前版本。"""
    manifest, archive, historical = None, None, []
    if historical_manifest is not None:
        path = checked(Path(historical_manifest))
        assert path.parent == checked(ROOT / "docs/evidence")
        assert path.name.startswith("KCE-014-full-baseline-input-") and path.suffix == ".json"
        manifest = strict_json(path)
        archive_path = checked(path.parent / relative(manifest["archive"]))
        assert archive_path.parent == path.parent
        outer_hash, size = hashlib.sha256(), 0
        with archive_path.open("rb") as source:
            while chunk := source.read(65536):
                size += len(chunk)
                assert size <= 128 * 1024 * 1024
                outer_hash.update(chunk)
        assert outer_hash.hexdigest() == manifest["source_sha"]
        archive = zipfile.ZipFile(archive_path)
    try:
        if archive is not None:
            infos = archive.infolist()
            assert len(infos) <= 4096 and len({info.filename for info in infos}) == len(infos)
            assert all(0 <= info.file_size <= 8 * 1024 * 1024 for info in infos)
            assert sum(info.file_size for info in infos) <= 128 * 1024 * 1024
        for name, expected in verified["source_sha256"].items():
            name = relative(name)
            if digest(ROOT / name) != expected:
                assert archive is not None and manifest["files"].get(name) == expected
                hasher, consumed = hashlib.sha256(), 0
                with archive.open(name) as source:
                    while chunk := source.read(65536):
                        consumed += len(chunk)
                        assert consumed <= 8 * 1024 * 1024
                        hasher.update(chunk)
                assert hasher.hexdigest() == expected
                historical.append(name)
    finally:
        if archive is not None:
            archive.close()
    return dict(preparation_source_archive_sha256=manifest["source_sha"] if manifest else None,
                historical_preparation_files=historical)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("--historical-source-manifest")
    args = parser.parse_args()
    supplied = Path(args.source)
    assert supplied.is_absolute() and ".." not in supplied.parts
    source = checked(supplied)
    allowed_parent = checked(ROOT / "runtime/kce014")
    assert source.parent == allowed_parent and source.name.startswith("full-authority-linux-")
    checked(source / "ownership.json")
    checked(source / "host-verified.json")
    checked(source / "frozen.json")
    ownership = json.loads((source / "ownership.json").read_bytes())
    verified = json.loads((source / "host-verified.json").read_bytes())
    cid = ownership["cid"]
    assert cid == verified["cid"] and len(cid) == 64 and all(c in "0123456789abcdef" for c in cid)
    assert verified["stopped"] and verified["source_unchanged"]
    state = json.loads(subprocess.check_output(["docker", "inspect", "--format", "{{json .State}}", cid], cwd=ROOT, text=True))
    assert not state["Running"] and state["Pid"] == 0 and state["ExitCode"] == 0
    frozen = json.loads((source / "frozen.json").read_bytes())
    assert digest(source / "frozen.json") == verified["frozen_sha256"]
    assert frozen["active_count"] == frozen["publication_count"] == frozen["note_count"] == 1000
    revision_proof = check_preparation_revision(verified, args.historical_source_manifest)
    reader_paths = list((ROOT / "packages/kce_core").rglob("*.py"))+list((ROOT / "specs").glob("*.json"))
    reader_paths += [Path(__file__), ROOT / "scripts/kce-mcp.py"]
    reader_source = {p.relative_to(ROOT).as_posix(): digest(p) for p in reader_paths}
    base = ROOT / "runtime/kce014" / ("authority-full-eval-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    base.mkdir()
    checked(base)
    save(base / "import-ownership.json", dict(source=str(source), cid=cid,
         scope="explicit synthetic evaluation import; original Linux reviewers unchanged; not product recovery activation"))
    for name in ("vault", "capabilities", "deployment.yaml", "deployment.harness.json", "tasks.json", "frozen.json", "seed-events.json"):
        target = base / name
        assert not target.exists()
        result = subprocess.run(["docker", "cp", cid+":/data/"+name, str(target)], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=300)
        assert result.returncode == 0, "Synthetic fixture copy failed; preserve partial destination"
        checked(target)
    assert digest(base / "frozen.json") == verified["frozen_sha256"]
    assert files(base / "vault/.knowledge") == frozen["knowledge_control_sha256"]
    for mapping in (frozen["knowledge_control_sha256"], frozen["dataset"], frozen["capability_sha256"], frozen["deployment_control_sha256"]):
        assert all(relative(name) == name for name in mapping)
    assert {p.name for p in (base / "vault").iterdir()} == {"wiki", "inbox", ".knowledge"}
    expected_inbox = {}
    for path in (base / "vault/.knowledge/candidates").glob("*/candidate.json"):
        candidate = json.loads(path.read_bytes())
        assert candidate["draft"].startswith("inbox/") and ".." not in Path(candidate["draft"]).parts
        draft_relative = candidate["draft"][len("inbox/"):]
        assert draft_relative not in expected_inbox
        expected_inbox[draft_relative] = candidate["draft_sha256"]
    assert len(expected_inbox) == 1000 and files(base / "vault/inbox") == expected_inbox
    assert {"vault/wiki/"+n:s for n,s in files(base / "vault/wiki").items()} == frozen["dataset"]
    assert files(base / "capabilities") == frozen["capability_sha256"]
    assert capability_snapshot(base / "capabilities") == frozen["capability_snapshot"]
    assert digest(base / "tasks.json") == frozen["tasks_sha256"]
    assert all(digest(base / name) == sha for name,sha in frozen["deployment_control_sha256"].items())
    assert digest(base / "seed-events.json") == frozen["seed_events_sha256"]
    # 仅复用已一致备份的合成事件种子；BM DB/config 不复制、不直接修改。
    (base / "runtime").mkdir()
    seed_relative = relative(frozen["seed_backup_relative"])
    assert seed_relative.startswith("runtime/") and seed_relative.endswith(".sqlite3")
    result = subprocess.run(["docker", "cp", cid+":/data/"+seed_relative, str(base / "runtime/observatory.sqlite3")],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0 and digest(base / "runtime/observatory.sqlite3") == frozen["seed_backup_sha256"]
    store = EventStore(base / "runtime", "kce014-authority-eval")
    assert store.read_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z") == json.loads((base / "seed-events.json").read_bytes())
    control = files(base / "vault/.knowledge")
    async def index(profile):
        await BasicMemoryCLI(base / "vault", base / "runtime" / profile, index_timeout_seconds=600).index()
        assert files(base / "vault/.knowledge") == control
        assert {"vault/wiki/"+n:s for n,s in files(base / "vault/wiki").items()} == frozen["dataset"]
    started = datetime.now(timezone.utc).isoformat()
    await index("bm-baseline")
    await index("bm")
    authority = PublicationAuthority(base / "vault", "kce014-authority-eval")
    with authority.read_scope() as final_paths:
        grants = [authority.lookup(row["id"]) for row in frozen["approvals"].values()]
        assert len(grants) == 1000 and all(grants)
        final_paths()
    assert all(digest(ROOT / name) == value for name,value in reader_source.items())
    save(base / "import-verified.json", dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base),
        official_index_started_at=started, actual_approved_count=1000, policy_unchanged=True, markdown_unchanged=True,
        original_tasks_sha256=frozen["original_tasks_sha256"], source_fixture=str(source), source_frozen_sha256=verified["frozen_sha256"],
        current_reader_source_sha256=reader_source, preparation_revision_proof=revision_proof,
        scope="Linux synthetic reviewer approvals read on Windows; new official derived indices; no Windows reviewer authentication/model/benchmark claim"))
    print(json.dumps(dict(fixture=str(base), active=1000, stage="imported-and-indexed")), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
