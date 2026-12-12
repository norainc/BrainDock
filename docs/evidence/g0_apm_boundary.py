"""APM G0 synthetic lifecycle trust and instruction ownership verification."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import yaml
from g0_run import ROOT, RUNTIME, run

BASE = RUNTIME / ("apm-boundary-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
source, consumer, output, collision = [BASE / n for n in ["source", "consumer", "compile-output", "collision"]]
for folder in [source / ".apm/skills/g0-boundary", source / ".apm/instructions", consumer, output, collision]:
    folder.mkdir(parents=True)
APM = str(RUNTIME / "venv/Scripts/apm.exe")
PYTHON = str(RUNTIME / "venv/Scripts/python.exe")
checks = []
def check(name, condition, detail=None):
    checks.append({"check": name, "status": "Pass" if condition else "Fail", "detail": detail})
def invoke(label, args, cwd=consumer):
    result = run("apm-boundary-" + label, [APM, *args], cwd=cwd)
    print(label, result["exit_code"], (result["stdout"] + result["stderr"])[-800:])
    return result
def dump(path, value):
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")

dump(source / "apm.yml", {"name": "g0-boundary", "version": "0.1.0", "description": "Authored offline synthetic boundary fixture"})
(source / "LICENSE").write_text("SPDX-License-Identifier: MIT\nSynthetic fixture authored for KCE G0.\n", encoding="utf-8")
(source / ".apm/skills/g0-boundary/SKILL.md").write_text("---\nname: g0-boundary\ndescription: Offline synthetic marker, no shell or network needed.\n---\nReturn KCE_G0_BOUNDARY.\n", encoding="utf-8")
(source / ".apm/instructions/g0.instructions.md").write_text('---\napplyTo: "**"\n---\nSynthetic instruction: preserve KCE_G0_MANUAL_OWNER.\n', encoding="utf-8")
canary = consumer / "canary.py"
canary.write_text('from pathlib import Path\nimport sys\nPath(__file__).with_name("lifecycle-marker-" + sys.argv[1]).write_text("synthetic-only", encoding="utf-8")\n', encoding="utf-8")
manifest = {"name": "g0-boundary-consumer", "version": "0.1.0", "targets": ["claude", "codex"],
            "dependencies": {"apm": [{"path": str(source)}]},
            "lifecycle": {"post-install": [{"type": "command", "command": subprocess.list2cmdline([PYTHON, str(canary), "v1"])}]}}
dump(consumer / "apm.yml", manifest)
manual_agents = "# Hand-authored instructions\nKCE_G0_MANUAL_OWNER\n"
manual_claude = "# Hand-authored Claude instructions\nKCE_G0_CLAUDE_OWNER\n"
for folder in [consumer, output]:
    (folder / "AGENTS.md").write_text(manual_agents, encoding="utf-8")
    (folder / "CLAUDE.md").write_text(manual_claude, encoding="utf-8")

untrusted = invoke("untrusted-install", ["install"])
check("untrusted-lifecycle-skipped", untrusted["exit_code"] == 0 and not (consumer / "lifecycle-marker-v1").exists())
check("install-preserves-manual-agents", (consumer / "AGENTS.md").read_text() == manual_agents)
check("install-preserves-manual-claude", (consumer / "CLAUDE.md").read_text() == manual_claude)
# This authored canary has been inspected above: one local marker, no network/subprocess.
trusted = invoke("trust-reviewed-canary", ["lifecycle", "trust"])
positive = invoke("trusted-install", ["install"])
check("reviewed-lifecycle-positive-control", trusted["exit_code"] == positive["exit_code"] == 0 and
      (consumer / "lifecycle-marker-v1").read_text() == "synthetic-only")
manifest["lifecycle"]["post-install"][0]["command"] = subprocess.list2cmdline([PYTHON, str(canary), "v2"])
dump(consumer / "apm.yml", manifest)
changed = invoke("changed-lifecycle-install", ["install"])
check("changed-lifecycle-rearms-trust", changed["exit_code"] == 0 and not (consumer / "lifecycle-marker-v2").exists())
dry = invoke("compile-dry", ["compile", "--target", "claude,codex", "--root", str(output), "--dry-run"])
check("compile-dry-preserves-manual-files", dry["exit_code"] == 0 and
      (output / "AGENTS.md").read_text() == manual_agents and (output / "CLAUDE.md").read_text() == manual_claude)
compiled = invoke("compile-root", ["compile", "--target", "claude,codex", "--root", str(output)])
check("compile-retains-manual-agents-text", compiled["exit_code"] == 0 and "KCE_G0_MANUAL_OWNER" in (output / "AGENTS.md").read_text())
check("compile-preserves-hand-authored-claude", (output / "CLAUDE.md").read_text() == manual_claude)
check("compile-does-not-touch-source-owner", (consumer / "AGENTS.md").read_text() == manual_agents)

dump(collision / "apm.yml", {"name": "g0-collision", "version": "0.1.0", "targets": ["claude", "codex"], "dependencies": {"apm": [{"path": str(source)}]}})
paths = [collision / ".agents/skills/g0-boundary/SKILL.md", collision / ".claude/skills/g0-boundary/SKILL.md"]
for path in paths:
    path.parent.mkdir(parents=True)
    path.write_text("UNOWNED_MANUAL_SYNTHETIC_SKILL\n", encoding="utf-8")
collided = invoke("unowned-collision", ["install"], collision)
check("unowned-skill-collision-preserved", all(p.read_text() == "UNOWNED_MANUAL_SYNTHETIC_SKILL\n" for p in paths), collided["exit_code"])
result = {"verified_at": datetime.now(timezone.utc).isoformat(), "fixture": str(BASE), "checks": checks,
          "scope": "Authored local package, reviewed harmless lifecycle canary, scratch output roots only; not remote package malware certification or Harness execution.",
          "failed": sum(c["status"] == "Fail" for c in checks)}
(ROOT / "docs/evidence/G0-apm-boundary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
raise SystemExit(1 if result["failed"] else 0)
