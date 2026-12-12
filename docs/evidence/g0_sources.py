"""G0 read-only source capture; downloads metadata/text, never executes it."""
import hashlib
import json
from pathlib import Path
import urllib.request
from datetime import datetime, timezone

OUT = Path(__file__).parent / "sources"
OUT.mkdir(exist_ok=True)
records = []

def fetch(url, name):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KCE-G0-verification"})
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read()
            final_url = response.url
        (OUT / name).write_bytes(body)
        records.append({"url": url, "resolved_url": final_url, "file": name,
                        "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
                        "fetched_at": datetime.now(timezone.utc).isoformat()})
        return json.loads(body) if name.endswith(".json") else body
    except Exception as exc:
        records.append({"url": url, "file": name, "error": str(exc)})
        return None

for package in ["basic-memory", "apm-cli", "mcp"]:
    data = fetch(f"https://pypi.org/pypi/{package}/json", f"{package}-pypi.json")
    if data:
        info = data["info"]
        print(package, json.dumps({k: info.get(k) for k in
              ["version", "requires_python", "license", "license_expression", "project_urls", "requires_dist"]}))

for label, repo in [("bm", "basicmachines-co/basic-memory"), ("apm", "microsoft/apm"),
                    ("awr", "originoneai/awr"), ("dsh", "deepseek-ai/deepseek-harness"),
                    ("mcp", "modelcontextprotocol/python-sdk")]:
    meta = fetch(f"https://api.github.com/repos/{repo}", f"{label}-repo.json")
    if not meta:
        continue
    branch = meta["default_branch"]
    commit = fetch(f"https://api.github.com/repos/{repo}/commits/{branch}", f"{label}-commit.json")
    release = fetch(f"https://api.github.com/repos/{repo}/releases?per_page=5", f"{label}-releases.json")
    if commit:
        sha = commit["sha"]
        fetch(f"https://raw.githubusercontent.com/{repo}/{sha}/README.md", f"{label}-README.md")
        fetch(f"https://raw.githubusercontent.com/{repo}/{sha}/{'package.json' if label == 'dsh' else 'Cargo.toml' if label == 'awr' else 'pyproject.toml'}", f"{label}-project.txt")
        fetch(f"https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1", f"{label}-tree.json")
        print(label, sha, meta.get("license"), [(r["tag_name"], r["prerelease"]) for r in release or []])

(OUT / "index.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
