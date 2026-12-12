"""Capture pinned release docs and hash-verified wheels without execution."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).parent
SOURCES = ROOT / "sources"
RUNTIME = ROOT.parents[1] / "runtime" / "g0"
RUNTIME.mkdir(parents=True, exist_ok=True)

def download(job):
    url, target, expected = job
    try:
        data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "KCE-G0"}), timeout=30).read()
        digest = hashlib.sha256(data).hexdigest()
        if expected and expected != digest:
            raise ValueError("SHA256 mismatch")
        target.write_bytes(data)
        return {"url": url, "file": str(target.relative_to(ROOT.parents[1])), "sha256": digest, "bytes": len(data)}
    except Exception as exc:
        return {"url": url, "error": str(exc)}

jobs = []
for package in ["basic-memory", "apm-cli", "mcp"]:
    data = json.loads((SOURCES / f"{package}-pypi.json").read_text(encoding="utf-8"))
    wheel = next(x for x in data["urls"] if x["filename"].endswith("py3-none-any.whl"))
    jobs.append((wheel["url"], RUNTIME / wheel["filename"], wheel["digests"]["sha256"]))

docs = {
    "bm": ("basicmachines-co/basic-memory", "v1.0.0", ["pyproject.toml", "LICENSE", "src/basic_memory/config.py", "src/basic_memory/config_models.py", "src/basic_memory/cli/main.py", "src/basic_memory/mcp/tools/read.py", "src/basic_memory/mcp/tools/write.py", "src/basic_memory/mcp/tools/search.py"]),
    "apm": ("microsoft/apm", "v0.39.1", ["pyproject.toml", "LICENSE", "LICENSING.md", "src/apm_cli/entrypoint.py", "docs/src/content/docs/reference/cli/compile.md", "docs/src/content/docs/reference/cli/install.md"]),
    "awr": ("originoneai/awr", "v0.7.0", ["Cargo.toml", "LICENSE", "README.md"]),
    "mcp": ("modelcontextprotocol/python-sdk", "v2.3.0", ["pyproject.toml", "LICENSE", "README.md"]),
    "dsh": ("deepseek-ai/deepseek-harness", "dsh-v0.2.3-alpha.3", ["package.json", "LICENSE", "docs/subsystems/mcp.md", "docs/subsystems/tools.md", "docs/subsystems/skills.md", "docs/user/guide/mcp-memory.md", "docs/cli-help.md", "packages/mcp/mcp-client/README.md"]),
}
for label, (repo, ref, paths) in docs.items():
    for path in paths:
        jobs.append((f"https://raw.githubusercontent.com/{repo}/{ref}/{path}", SOURCES / (label + "-pinned-" + path.replace("/", "_")), None))

with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(download, jobs))
(SOURCES / "artifacts.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
for wheel in RUNTIME.glob("*.whl"):
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.endswith(("entry_points.txt", "METADATA")):
                (SOURCES / (wheel.name + "-" + name.split("/")[-1])).write_bytes(archive.read(name))
print(json.dumps({"downloaded": sum("error" not in r for r in results), "failed": [r for r in results if "error" in r]}, ensure_ascii=False))
