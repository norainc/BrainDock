"""G0: verify an actual UI edit across BM instances and local Git clones."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import frontmatter
import g0_run
from g0_run import ROOT, RUNTIME, run

BASE = RUNTIME / "obsidian-loop"
A, B = BASE / "vault-a", BASE / "vault-b"
NOTE = "G0 Obsidian Loop.md"
BM = str(RUNTIME / "venv/Scripts/bm.exe")
checks = []

def execute(label, args, cwd=BASE):
    result = run("obsidian-" + label, args, cwd=cwd, timeout=120)
    if result["exit_code"]:
        raise RuntimeError(f"{label}: {result['stderr']} {result['stdout']}")
    return result

def bm(label, vault, config, args):
    g0_run.ENV.update(BASIC_MEMORY_CONFIG_DIR=str(BASE / config), BASIC_MEMORY_HOME=str(vault))
    return execute(label, [BM, *args])

def check(name, passed, detail=None):
    checks.append({"check": name, "status": "Pass" if passed else "Fail", "detail": detail})

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def prepare():
    assert (A / NOTE).exists() and not (A / ".git").exists()
    assert frontmatter.load(A / NOTE)["revision"] == 1
    (A / ".gitignore").write_text(".obsidian/\n.trash/\n", encoding="utf-8")
    execute("remote-init", ["git", "init", "--bare", str(BASE / "remote.git")])
    execute("a-init", ["git", "init"], A)
    execute("a-name", ["git", "config", "user.name", "KCE Synthetic G0"], A)
    execute("a-email", ["git", "config", "user.email", "g0@example.invalid"], A)
    execute("a-stage-baseline", ["git", "add", ".gitignore", NOTE, "Source Demo.md"], A)
    execute("a-commit-baseline", ["git", "commit", "-m", "Synthetic Vault baseline revision 1"], A)
    execute("a-remote", ["git", "remote", "add", "origin", str(BASE / "remote.git")], A)
    execute("a-push-baseline", ["git", "push", "-u", "origin", "HEAD"], A)
    execute("b-clone", ["git", "clone", str(BASE / "remote.git"), str(B)])
    bm("a-index-baseline", A, "bm-a", ["project", "index", "main"])
    bm("b-index-baseline", B, "bm-b", ["project", "index", "main"])
    data = {"created_at": datetime.now(timezone.utc).isoformat(), "baseline_note_sha256": digest(A / NOTE),
            "baseline_git_sha": execute("a-head-baseline", ["git", "rev-parse", "HEAD"], A)["stdout"].strip(),
            "ui_edit_required": True, "note": str(A / NOTE), "expected_id": "KB-G0-OBSIDIAN-001"}
    (ROOT / "docs/evidence/Obsidian-loop-baseline.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps(data))

def verify():
    baseline = json.loads((ROOT / "docs/evidence/Obsidian-loop-baseline.json").read_text())
    note = frontmatter.load(A / NOTE)
    check("ui-edit-saved-to-disk", digest(A / NOTE) != baseline["baseline_note_sha256"] and
          note["revision"] == 2 and "G0_OBSIDIAN_UI_EDIT_20261129" in note.content)
    check("stable-id-source-and-custom-yaml", note["id"] == baseline["expected_id"] and
          note["sources"] == ["SRC-DEMO-001"] and note["scope"] == "personal" and note["status"] == "draft")
    check("wikilink-written-by-ui", "[[Source Demo]]" in note.content)
    if any(c["status"] == "Fail" for c in checks):
        raise RuntimeError(json.dumps(checks))
    a_before = digest(A / NOTE)
    bm("a-index-ui", A, "bm-a", ["project", "index", "main"])
    a_read = json.loads(bm("a-read-ui", A, "bm-a", ["tool", "read", NOTE, "--json", "--local"])["stdout"])
    check("bm-a-reads-ui-edit", "G0_OBSIDIAN_UI_EDIT_20261129" in a_read["content"])
    check("bm-index-does-not-rewrite-authority", digest(A / NOTE) == a_before)
    execute("a-stage-ui", ["git", "add", NOTE], A)
    execute("a-commit-ui", ["git", "commit", "-m", "Actual Obsidian UI edit revision 2"], A)
    execute("a-push-ui", ["git", "push", "origin", "HEAD"], A)
    execute("b-pull-ui", ["git", "pull", "--ff-only"], B)
    bm("b-index-ui", B, "bm-b", ["project", "index", "main"])
    b_read = json.loads(bm("b-read-ui", B, "bm-b", ["tool", "read", NOTE, "--json", "--local"])["stdout"])
    b_note = frontmatter.load(B / NOTE)
    check("git-other-clone-byte-identical", digest(A / NOTE) == digest(B / NOTE))
    check("bm-b-reads-ui-edit", "G0_OBSIDIAN_UI_EDIT_20261129" in b_read["content"])
    check("other-instance-id-revision-source", b_note["id"] == baseline["expected_id"] and
          b_note["revision"] == 2 and b_note["sources"] == ["SRC-DEMO-001"])
    a_sha = execute("a-head-ui", ["git", "rev-parse", "HEAD"], A)["stdout"].strip()
    b_sha = execute("b-head-ui", ["git", "rev-parse", "HEAD"], B)["stdout"].strip()
    check("git-heads-match", a_sha == b_sha)
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
              "source_git_sha": a_sha, "note_sha256": digest(A / NOTE), "metadata": dict(b_note.metadata),
              "scope": "Actual Obsidian UI edit + BM isolated configurations + local Git remote; no human publication approval, real second device or OS security isolation certified."}
    (ROOT / "docs/evidence/G0-obsidian-loop.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if any(c["status"] == "Fail" for c in checks):
        raise SystemExit(1)

def recover():
    """Preserve index-induced changes, then sync a canonicalized synthetic snapshot."""
    baseline = json.loads((ROOT / "docs/evidence/Obsidian-loop-baseline.json").read_text())
    current = frontmatter.load(A / NOTE)
    check("actual-ui-edit-saved", current["revision"] == 2 and
          current["id"] == baseline["expected_id"] and "G0_OBSIDIAN_UI_EDIT_20261129" in current.content and
          "[[Source Demo]]" in current.content)
    diff = execute("b-index-induced-diff", ["git", "diff", "--", NOTE, "Source Demo.md"], B)
    check("index-induced-git-drift-observed", "permalink:" in diff["stdout"])
    for name in [NOTE, "Source Demo.md"]:
        prior = frontmatter.loads(execute("b-baseline-" + name.split('.')[0].replace(' ', '-'), ["git", "show", "HEAD:" + name], B)["stdout"])
        local = frontmatter.load(B / name)
        check("no-authored-content-lost:" + name,
              {k:v for k,v in local.metadata.items() if k != "permalink"} == prior.metadata and
              local.content.strip() == prior.content.strip())
    if any(c["status"] == "Fail" for c in checks):
        raise RuntimeError(json.dumps(checks))
    execute("b-preserve-normalization", ["git", "stash", "push", "-m", "Retain synthetic BM index normalization before sync", "--", NOTE, "Source Demo.md"], B)
    retained = execute("b-stash-ref", ["git", "rev-parse", "refs/stash"], B)["stdout"].strip()
    # A's source-note normalization is explicitly captured, never discarded.
    execute("a-stage-normalized-source", ["git", "add", "Source Demo.md"], A)
    execute("a-commit-normalized-source", ["git", "commit", "-m", "Record BM canonical metadata for synthetic source"], A)
    execute("a-push-normalized", ["git", "push", "origin", "HEAD"], A)
    execute("b-pull-preserved", ["git", "pull", "--ff-only"], B)
    before_b = digest(B / NOTE)
    bm("b-index-after-pull", B, "bm-b", ["project", "index", "main"])
    b_read = json.loads(bm("b-read-after-pull", B, "bm-b", ["tool", "read", NOTE, "--json", "--local"])["stdout"])
    b_note = frontmatter.load(B / NOTE)
    check("bm-other-instance-marker", "G0_OBSIDIAN_UI_EDIT_20261129" in b_read["content"])
    check("other-instance-id-revision-source", b_note["id"] == baseline["expected_id"] and
          b_note["revision"] == 2 and b_note["sources"] == ["SRC-DEMO-001"])
    check("canonical-note-not-rewritten", before_b == digest(B / NOTE))
    check("cloned-note-byte-identical", digest(A / NOTE) == digest(B / NOTE))
    for name, vault in [("a", A), ("b", B)]:
        check("canonical-git-clean:" + name, not execute(name + "-final-status", ["git", "status", "--porcelain"], vault)["stdout"].strip())
    a_sha = execute("a-final-head", ["git", "rev-parse", "HEAD"], A)["stdout"].strip()
    b_sha = execute("b-final-head", ["git", "rev-parse", "HEAD"], B)["stdout"].strip()
    check("git-heads-match", a_sha == b_sha)
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
              "source_git_sha": a_sha, "retained_b_stash_sha": retained, "note_sha256": digest(A / NOTE),
              "metadata": dict(b_note.metadata), "scope": "Actual Obsidian UI + BM A/B + local Git. Initial index normalization blocked pull; preserved in stash, explicitly canonicalized, then replayed. No human publication/second-device/OS isolation acceptance."}
    (ROOT / "docs/evidence/G0-obsidian-loop.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    if any(c["status"] == "Fail" for c in checks):
        raise SystemExit(1)

if __name__ == "__main__":
    {"prepare": prepare, "verify": verify, "recover": recover}[sys.argv[1]]()
