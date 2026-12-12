"""Canonical LF Git replay and public BM index-loss recovery on synthetic data."""
from datetime import datetime, timezone
import hashlib
import json
import time
import frontmatter
import g0_run
from g0_obsidian_loop import ROOT, BASE, A, B, NOTE, BM, execute, bm, digest

checks = []
def check(name, passed, detail=None):
    checks.append({"check": name, "status": "Pass" if passed else "Fail", "detail": detail})

before = {name: (vault / NOTE).read_bytes() for name, vault in [("a", A), ("b", B)]}
check("initial-byte-difference-is-only-line-endings", before["a"] != before["b"] and
      before["a"].replace(b"\r\n", b"\n") == before["b"].replace(b"\r\n", b"\n"))
(A / ".gitattributes").write_text("*.md text eol=lf\n", encoding="utf-8")
execute("a-stage-eol-contract", ["git", "add", ".gitattributes"], A)
execute("a-commit-eol-contract", ["git", "commit", "-m", "Declare LF Markdown checkout for reproducible synthetic hashes"], A)
execute("a-push-eol-contract", ["git", "push", "origin", "HEAD"], A)
C = BASE / "vault-c"
assert not C.exists(), "Fresh clone required; preserve any previous fixture."
execute("c-clone-canonical", ["git", "clone", str(BASE / "remote.git"), str(C)])
check("fresh-checkout-byte-identical", digest(A / NOTE) == digest(C / NOTE))
pre_index = {p.name: digest(p) for p in C.glob("*.md")}
bm("c-index-canonical", C, "bm-c", ["project", "index", "main"])
check("canonical-index-does-not-rewrite-files", pre_index == {p.name: digest(p) for p in C.glob("*.md")})
read = json.loads(bm("c-read-ui", C, "bm-c", ["tool", "read", NOTE, "--json", "--local"])["stdout"])
note = frontmatter.loads(read["content"])
check("bm-c-reads-ui-id-revision-source", note["id"] == "KB-G0-OBSIDIAN-001" and
      note["revision"] == 2 and note["sources"] == ["SRC-DEMO-001"] and
      "G0_OBSIDIAN_UI_EDIT_20261129" in note.content)
context = bm("c-context-ui", C, "bm-c", ["tool", "context", NOTE, "--depth", "1", "--json", "--local"])
check("bm-relation-visible", "Source Demo" in context["stdout"])
check("git-clean-after-bm-index", not execute("c-status-index", ["git", "status", "--porcelain"], C)["stdout"].strip())
started = time.perf_counter()
reset = g0_run.run("obsidian-c-public-reset-reindex", [BM, "reset", "--reindex"], cwd=BASE, timeout=120, input_text="y\n")
check("public-index-reset-rebuild", reset["exit_code"] == 0, reset["stdout"][-1200:])
restored = bm("c-read-rebuilt", C, "bm-c", ["tool", "read", NOTE, "--json", "--local"])
check("rebuilt-index-reads-ui-marker", "G0_OBSIDIAN_UI_EDIT_20261129" in restored["stdout"])
check("index-recovery-preserves-markdown", pre_index == {p.name: digest(p) for p in C.glob("*.md")})
check("git-clean-after-index-recovery", not execute("c-status-rebuilt", ["git", "status", "--porcelain"], C)["stdout"].strip())
result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
          "source_git_sha": execute("c-final-head", ["git", "rev-parse", "HEAD"], C)["stdout"].strip(),
          "note_sha256": digest(C / NOTE), "index_reset_rebuild_and_read_seconds": round(time.perf_counter()-started,3),
          "note_id": note["id"], "note_revision": note["revision"], "source_refs": note["sources"],
          "scope": "Actual Obsidian UI + canonical LF Git clone + isolated BM index + public reset/reindex; two synthetic notes only. Not real-device, publication, cloud remote or OS isolation acceptance."}
(ROOT / "docs/evidence/G0-obsidian-canonical-replay.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
raise SystemExit(1 if any(c["status"] == "Fail" for c in checks) else 0)
