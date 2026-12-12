"""封存本轮全批准基准可执行源码；不初始化或提交Git，不包含运行库/凭据。"""
import argparse
import hashlib
import json
import re
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', default='baseline-20261203')
    phase = parser.parse_args().phase
    if not re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', phase):
        parser.error('phase只能包含ASCII字母、数字和单连字符')
    paths = []
    for directory, suffix in (("packages/kce_core", ".py"), ("tests", ".py"), ("specs", ".json"),
                              ("scripts", ".py"), ("ci", ".py"), ("migrations", ".sql")):
        paths.extend((ROOT / directory).rglob("*"+suffix))
    names = ["pyproject.toml", "docs/evidence/g0_run.py", "docs/evidence/kce009_eval.py",
             "docs/evidence/kce014_public_index_probe.py", "docs/evidence/kce014_public_index_host.py",
             "docs/evidence/kce014_container_lifecycle.py", "docs/evidence/kce014_full_authority_prepare.py",
             "docs/evidence/kce014_full_authority_host.py", "docs/evidence/kce014_full_authority_import.py",
             "docs/evidence/kce014_full_authority_benchmark.py", "docs/evidence/kce014_freeze_full_input.py",
             "docs/evidence/kce014_ci_snapshot.py", "docs/evidence/kce014_full_profile.py"]
    paths.extend(ROOT / name for name in names)
    payload = {}
    for path in sorted(set(paths)):
        assert not path.is_symlink() and not path.is_junction() and path.resolve().is_relative_to(ROOT.resolve())
        payload[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    hashes = {name: hashlib.sha256(raw).hexdigest() for name,raw in payload.items()}
    manifest_raw = json.dumps(hashes, sort_keys=True, ensure_ascii=False, indent=2).encode()
    archive = ROOT / f"docs/evidence/KCE-014-full-{phase.rsplit('-', 1)[0]}-input-{phase.rsplit('-', 1)[-1]}.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED) as bundle:
        for name, raw in payload.items():
            bundle.writestr(name, raw)
        bundle.writestr("input-manifest.json", manifest_raw)
    with zipfile.ZipFile(archive) as bundle:
        assert set(bundle.namelist()) == set(hashes) | {"input-manifest.json"}
        assert bundle.read("input-manifest.json") == manifest_raw
        assert all(hashlib.sha256(bundle.read(name)).hexdigest() == value for name,value in hashes.items())
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == value for name,value in hashes.items())
    source_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    report = dict(source_kind="actual source ZIP content, not Git commit", archive=archive.name,
                  source_sha=source_sha, files=hashes, checks=dict(current_equals_manifest=True,
                  zip_equals_manifest=True, zip_exact_file_set=True), scope="executable baseline source only; synthetic dataset and dependency versions remain separately frozen")
    path = archive.with_suffix('.json')
    with path.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(files=len(hashes), source_sha=source_sha, report=str(path))))


if __name__ == "__main__":
    main()
