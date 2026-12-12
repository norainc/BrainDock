"""只读Win32规范路径微验；不是生产鉴权实现或A06通过证据。"""
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.knowledge import safe_note_path


def main():
    assert os.name == "nt"
    base = Path(sys.argv[1]).absolute()
    assert base.parent == ROOT / "runtime/kce014" and base.name.startswith("authority-full-eval-")
    frozen = json.loads((base / "frozen.json").read_bytes())
    root = base / "vault"
    assert root.resolve() == root
    relatives = [name[len("vault/"):] for name in sorted(frozen["dataset"])]
    assert len(relatives) == 1000
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    long_name = kernel.GetLongPathNameW
    long_name.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    long_name.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    expected = {name: safe_note_path(root, name) for name in relatives}

    def batch():
        parents, result = set(), {}
        for relative in relatives:
            path = root / relative
            for component in (path, *path.parents):
                if component not in parents:
                    info = os.lstat(component)
                    assert not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    parents.add(component)
            size = long_name(str(path), buffer, len(buffer))
            assert 0 < size < len(buffer)
            resolved = Path(buffer.value)
            assert resolved.is_relative_to(root)
            result[relative] = resolved
        return result

    def directory_batch():
        parents, directories, result = {}, {}, {}
        def facts(path):
            info = os.lstat(path)
            assert not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            return info
        def parent(path):
            if path not in parents:
                parents[path] = facts(path)
        for path in (root, *root.parents):
            parent(path)
        def names(path):
            parent(path)
            if path not in directories:
                with os.scandir(path) as entries:
                    mapping = {}
                    for entry in entries:
                        assert len(mapping) < 4096 and entry.name.casefold() not in mapping
                        mapping[entry.name.casefold()] = entry.name
                directories[path] = mapping
            return directories[path]
        for relative in relatives:
            current = root
            parts = Path(relative).parts
            for number, part in enumerate(parts):
                name = names(current).get(part.casefold())
                if name is None:
                    current = safe_note_path(root, relative)
                    break
                current = current / name
                if number < len(parts)-1:
                    parent(current)
                else:
                    facts(current)
            result[relative] = current
        for path, old in parents.items():
            new = facts(path)
            assert (new.st_dev, new.st_ino, new.st_mode, new.st_file_attributes) == (old.st_dev, old.st_ino, old.st_mode, old.st_file_attributes)
            if path in directories:
                assert new.st_mtime_ns == old.st_mtime_ns
        return result

    checks, rounds = {}, []
    for number in range(1, 4):
        order = ["original", "metadata-long-name", "directory-names-lstat"] if number % 2 else ["directory-names-lstat", "metadata-long-name", "original"]
        row = dict(round=number, order=order)
        for mode in order:
            start = time.perf_counter()
            result = ({name: safe_note_path(root, name) for name in relatives} if mode == "original" else
                      directory_batch() if mode == "directory-names-lstat" else batch())
            row[mode+"_ms"] = (time.perf_counter()-start)*1000
            assert result == expected
        rounds.append(row)
    checks["all-1000-paths-equal-original-in-three-orders"] = True
    # 8.3 alias is observed, never enabled/changed by this probe.
    short_name = kernel.GetShortPathNameW
    short_name.argtypes = long_name.argtypes
    short_name.restype = wintypes.DWORD
    sample = expected[relatives[0]]
    size = short_name(str(sample), buffer, len(buffer))
    alias_observed = 0 < size < len(buffer) and buffer.value.casefold() != str(sample).casefold()
    if alias_observed:
        alias = buffer.value
        size = long_name(alias, buffer, len(buffer))
        assert 0 < size < len(buffer) and Path(buffer.value) == sample
        checks["actual-short-alias-expands-to-same-canonical-target"] = True
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), rounds=rounds, checks=checks,
        short_alias_observed=alias_observed, source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        scope="well-formed frozen 1000 existing paths only; same-pass metadata/long-name equivalence prototype; no production change, adversarial safety certification or A06 p95 claim")
    phase = sys.argv[2] if len(sys.argv) > 2 else "initial"
    assert phase.replace("-", "").isalnum()
    suffix = "" if phase == "initial" else "-"+phase
    output = ROOT / ("docs/evidence/KCE-014-path-probe"+suffix+"-20261203.json")
    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
