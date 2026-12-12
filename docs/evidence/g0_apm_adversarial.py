"""APM synthetic source drift, rollback and authored-file collision checks."""
import json
from pathlib import Path
from g0_run import ROOT, RUNTIME, run

base = Path(json.loads((ROOT / "docs/evidence/G0-apm.json").read_text(encoding="utf-8"))["fixture"])
source = base / "source/.apm/skills/g0-synthetic/SKILL.md"
target = base / "target"
deployed = target / ".agents/skills/g0-synthetic/SKILL.md"
apm = str(RUNTIME / "venv/Scripts/apm.exe")
checks = []
def invoke(name, args):
    result = run(name, [apm, *args], cwd=target)
    print(name, result["exit_code"], (result["stdout"] + result["stderr"])[-1400:])
    return result
def check(name, condition):
    checks.append({"check": name, "status": "Pass" if condition else "Fail"})

v1 = source.read_bytes()
deployed_v1 = deployed.read_bytes()
source.write_bytes(v1.replace(b"SYNTHETIC_V1", b"SYNTHETIC_V2"))
frozen = invoke("apm-frozen-drift", ["install", "--frozen"])
check("frozen-refuses-changed-local-source", frozen["exit_code"] != 0 and deployed.read_bytes() == deployed_v1)
updated = invoke("apm-update-v2", ["install"])
check("install-v2", updated["exit_code"] == 0 and b"SYNTHETIC_V2" in deployed.read_bytes())
source.write_bytes(v1)
rollback = invoke("apm-rollback-v1", ["install"])
check("rollback-v1-generated-by-apm", rollback["exit_code"] == 0 and deployed.read_bytes() == deployed_v1)
deployed.write_text("MANUAL SYNTHETIC LOCAL EDIT\n", encoding="utf-8")
collision = invoke("apm-collision", ["install"])
check("manual-edit-preserved", deployed.read_text(encoding="utf-8") == "MANUAL SYNTHETIC LOCAL EDIT\n")
# APM may warn/skip with exit 0; refusal is judged by preserved bytes, not exit alone.
check("manual-edit-reported", any(x in (collision["stdout"] + collision["stderr"]).lower() for x in ["modif", "drift", "edit", "conflict", "collision"]))
result = {"checks": checks, "fixture": str(base), "collision_exit": collision["exit_code"],
          "scope": "Authored local package only; remote commit rollback and lifecycle-hook attacks remain untested."}
(ROOT / "docs/evidence/G0-apm-adversarial.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False))
