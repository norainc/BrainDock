"""Install an authored synthetic skill into an isolated APM project."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from g0_run import ROOT, RUNTIME, run

base = RUNTIME / ("apm-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
source, target = base / "source", base / "target"
skill = source / ".apm" / "skills" / "g0-synthetic"
skill.mkdir(parents=True)
target.mkdir()
(source / "apm.yml").write_text("name: g0-synthetic\nversion: 0.1.0\ndescription: Synthetic offline G0 skill\n", encoding="utf-8")
(source / "LICENSE").write_text("SPDX-License-Identifier: MIT\nSynthetic fixture authored for KCE G0.\n", encoding="utf-8")
(skill / "SKILL.md").write_text("---\nname: g0-synthetic\ndescription: Return the synthetic G0 marker without network or tools.\n---\nReturn KCE_G0_SYNTHETIC_V1.\n", encoding="utf-8")
(target / "apm.yml").write_text("name: g0-consumer\nversion: 0.1.0\ntargets: [claude, codex]\n", encoding="utf-8")
sentinel = "# Manual project instructions\nKCE_G0_KEEP_THIS_EXACTLY\n"
(target / "AGENTS.md").write_text(sentinel, encoding="utf-8")
apm = str(RUNTIME / "venv" / "Scripts" / "apm.exe")
def invoke(name, args):
    result = run(name, [apm, *args], cwd=target)
    print(name, result["exit_code"], (result["stdout"] + result["stderr"])[-2500:])
    return result
def hashes():
    return {str(p.relative_to(target)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in target.rglob("*") if p.is_file()}

before = hashes()
dry = invoke("apm-dry-run", ["install", str(source), "--target", "claude,codex", "--dry-run"])
dry_unchanged = before == hashes()
installed = invoke("apm-install", ["install", str(source), "--target", "claude,codex"])
first = hashes()
frozen = invoke("apm-frozen", ["install", "--frozen"])
frozen_unchanged = first == hashes()
compile_dry = invoke("apm-compile-dry", ["compile", "--target", "claude,codex", "--dry-run"])
compile_result = invoke("apm-compile", ["compile", "--target", "claude,codex"])
result = {"fixture": str(base), "dry_exit": dry["exit_code"], "dry_no_target_writes": dry_unchanged,
          "install_exit": installed["exit_code"], "frozen_exit": frozen["exit_code"],
          "frozen_byte_identical": frozen_unchanged, "manual_agents_preserved": (target / "AGENTS.md").read_text(encoding="utf-8") == sentinel,
          "compile_exit": compile_result["exit_code"], "files": hashes()}
(ROOT / "docs" / "evidence" / "G0-apm.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
