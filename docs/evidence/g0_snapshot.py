"""冻结 G0 检查输入的内容版本；SHA256 明确不是 Git commit。"""
import hashlib
import json
from pathlib import Path
import zipfile
from io import BytesIO
from g0_run import ROOT

EVIDENCE = ROOT / "docs/evidence"
paths = [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "CODEX-START.md",
         *sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")), *sorted((ROOT / "specs").glob("*.json")),
         *sorted(EVIDENCE.glob("g0_*.py")), EVIDENCE / "g0_dsh_probe.mjs",
         EVIDENCE / "G0-requirements.lock", EVIDENCE / "G0-linux-requirements.lock",
         EVIDENCE / "sources/pinned-commits.json", EVIDENCE / "sources/artifacts.json"]
files = [{"path": p.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
         for p in paths]
snapshot = {"version": 1, "kind": "g0-input-content-snapshot", "files": files,
    "meaning": "实际验证过程的设计、脚本、Schema、第三方锁和固定来源输入；不是 Git commit 或产品源码验收。"}
archive = EVIDENCE / "G0-input-source.zip"
buffer = BytesIO()
with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
    for item in files:
        entry = zipfile.ZipInfo(item["path"], date_time=(1980, 1, 1, 0, 0, 0))
        entry.compress_type = zipfile.ZIP_DEFLATED
        entry.external_attr = 0o100644 << 16
        bundle.writestr(entry, (ROOT / item["path"]).read_bytes())
archive_bytes = buffer.getvalue()
snapshot["archive"] = {"file": archive.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(archive_bytes).hexdigest()}
encoded = (json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
path = EVIDENCE / "G0-input-snapshot.json"
for target, data in [(archive, archive_bytes), (path, encoded)]:
    if target.exists() and target.read_bytes() != data:
        raise SystemExit("已有不同输入快照；请使用新的版本文件名，禁止覆盖历史绑定。")
archive.write_bytes(archive_bytes)
path.write_bytes(encoded)
print(json.dumps({"path": str(path), "source_sha": hashlib.sha256(encoded).hexdigest(), "kind": snapshot["kind"], "files": len(files)}, ensure_ascii=False))
