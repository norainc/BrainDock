"""Synthetic G0 checks; no production functionality or user data."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

import frontmatter
from jsonschema import Draft202012Validator, FormatChecker
import yaml

from g0_run import ROOT, RUNTIME, run

checks = []
def check(name, condition, detail):
    checks.append({"check": name, "status": "Pass" if condition else "Fail", "detail": detail})

def command(name, executable, args, cwd=ROOT):
    return run(name, [str(executable), *args], cwd=cwd)

def schema_checks():
    for name, paths in [("knowledge", ["examples/knowledge-note.md", "examples/source-note.md"]),
                        ("capability", ["examples/skills/sql-review/capability.yaml"]),
                        ("event", ["examples/events.jsonl"])]:
        schema = json.loads((ROOT / "specs" / (name + ".schema.json")).read_text())
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for path in paths:
            text = (ROOT / path).read_text(encoding="utf-8")
            values = ([frontmatter.loads(text).metadata] if path.endswith(".md") else
                      [json.loads(line) for line in text.splitlines()] if path.endswith(".jsonl") else
                      [yaml.safe_load(text)])
            for i, value in enumerate(values):
                errors = [e.message for e in validator.iter_errors(value)]
                check(f"schema:{path}:{i}", not errors, errors)
        if name == "knowledge":
            value = frontmatter.loads((ROOT / "examples/knowledge-note.md").read_text(encoding="utf-8")).metadata
            value.update(status="verified", sources=[])
            # A gap finding, not a failing schema test: publication invariants are absent.
            check("gap:published-without-source-accepted-by-schema", validator.is_valid(value),
                  "Expected reproduction of a design gap; this is NOT publication acceptance.")
            value["permalink"] = "demo"
            check("gap:bm-field-rejected-by-kce-schema", not validator.is_valid(value),
                  "BM-owned fields require an explicit adapter mapping.")

def git_checks():
    start = time.perf_counter()
    base = RUNTIME / ("git-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    base.mkdir()
    def git(name, args, cwd=base):
        return command("git-" + name, "git", args, cwd)
    check("git:bare-init", git("init", ["init", "--bare", "remote.git"])["exit_code"] == 0, "Local bare remote, no network credentials")
    for clone in ["a", "b"]:
        git("clone-" + clone, ["clone", str(base / "remote.git"), clone])
        git("name-" + clone, ["config", "user.name", "KCE Synthetic G0"], base / clone)
        git("email-" + clone, ["config", "user.email", "g0@example.invalid"], base / clone)
    a, b = base / "a", base / "b"
    note = "---\nid: KB-G0-GIT\nrevision: 1\n---\nSynthetic baseline\n"
    (a / "note.md").write_text(note, encoding="utf-8")
    git("add", ["add", "note.md"], a)
    git("commit", ["commit", "-m", "Synthetic revision one"], a)
    git("push", ["push", "origin", "HEAD"], a)
    git("pull", ["pull", "--ff-only"], b)
    check("git:cross-clone-content", (b / "note.md").read_text(encoding="utf-8") == note, "Exact shared Markdown")
    for clone, text in [(a, "A"), (b, "B")]:
        (clone / "note.md").write_text(note.replace("revision: 1", "revision: 2").replace("Synthetic baseline", text), encoding="utf-8")
        git("add-" + text, ["add", "note.md"], clone)
        git("commit-" + text, ["commit", "-m", "Synthetic concurrent " + text], clone)
    git("push-a2", ["push", "origin", "HEAD"], a)
    conflict = git("conflict", ["pull", "--no-rebase"], b)
    check("git:conflict-retains-both", conflict["exit_code"] != 0 and "<<<<<<<" in (b / "note.md").read_text(), "No auto overwrite; conflict markers preserved")
    git("abort", ["merge", "--abort"], b)
    git("restore", ["clone", str(base / "remote.git"), "restored"])
    sha_a = git("head-a", ["rev-parse", "HEAD"], a)["stdout"].strip()
    sha_restored = git("head-restored", ["rev-parse", "HEAD"], base / "restored")["stdout"].strip()
    check("git:restore-sha", sha_a == sha_restored, {"head": sha_a, "elapsed_seconds": round(time.perf_counter() - start, 3), "scope": "Git only; not BM/Observatory recovery or credential isolation"})

def bm_checks():
    bm = RUNTIME / "venv" / "Scripts" / "bm.exe"
    project = "g0-" + datetime.now(timezone.utc).strftime("%H%M%S")
    vault = RUNTIME / ("vault-" + project)
    vault.mkdir(exist_ok=True)
    command("bm-add-independent", bm, ["project", "add", project, str(vault), "--local"])
    note = (ROOT / "examples/knowledge-note.md").read_text(encoding="utf-8")
    # Disable embedding for synthetic notes; this field is BM-specific.
    note = note.replace("revision: 1", "revision: 1\nembed: false")
    result = command("bm-write-independent", bm, ["tool", "write", "--identifier", "g0.md", "--content", note, "--project", project, "--json", "--local"])
    target = vault / "g0.md"
    check("bm:write", result["exit_code"] == 0 and target.exists(), result["stdout"][:500])
    if not target.exists():
        return
    metadata = frontmatter.loads(target.read_text(encoding="utf-8")).metadata
    expected = frontmatter.loads(note).metadata
    check("bm:custom-frontmatter", all(metadata.get(k) == v for k, v in expected.items()), {"expected": expected, "actual": metadata})
    section = command("bm-read-section", bm, ["tool", "read", "g0.md", "--section", "Quick Knowledge", "--project", project, "--json", "--local"])
    check("bm:section-read", section["exit_code"] == 0 and "先明确查询目标" in json.loads(section["stdout"])["content"], "CLI section maps to bm_read; parse escaped JSON before assertions")
    # External editor emulation; not an Obsidian application test.
    edited = target.read_text(encoding="utf-8").replace("revision: 1", "revision: 2") + "\nG0_UNIQUE_REFRESH_29\n"
    target.write_text(edited, encoding="utf-8")
    command("bm-index", bm, ["project", "index", project])
    search = command("bm-search", bm, ["tool", "search", "G0_UNIQUE_REFRESH_29", "--mode", "text", "--project", project, "--json", "--local"])
    hits = json.loads(search["stdout"]).get("results", []) if search["exit_code"] == 0 else []
    check("bm:external-edit-reindex", bool(hits) and any("G0_UNIQUE_REFRESH_29" in h.get("content", "") for h in hits), search["stdout"][:1000])
    traversal = command("bm-traversal", bm, ["tool", "read", "../../outside.md", "--project", project, "--json", "--local"])
    check("bm:traversal-refused", traversal["exit_code"] != 0 or '"isError": true' in traversal["stdout"], traversal["stdout"][:600] + traversal["stderr"][-600:])
    bad_cas = command("bm-bad-cas", bm, ["tool", "write", "--identifier", "g0.md", "--content", note, "--overwrite", "--expected-checksum", "0" * 64, "--project", project, "--json", "--local"])
    check("bm:checksum-conflict", bad_cas["exit_code"] != 0 or "conflict" in bad_cas["stdout"].lower(), bad_cas["stdout"][:700])
    check("bm:cas-no-overwrite", target.read_text(encoding="utf-8") == edited, "Stale checksum did not overwrite external revision")

if __name__ == "__main__":
    for part in sys.argv[1:] or ["schema", "git", "bm"]:
        globals()[part + "_checks"]()
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
              "failed": sum(c["status"] == "Fail" for c in checks)}
    (ROOT / "docs" / "evidence" / ("G0-local-" + "-".join(sys.argv[1:] or ["all"]) + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
