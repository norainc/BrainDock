"""Verify authored G0 deliverables and recorded evidence, not product acceptance."""
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
checks = []
def check(name, passed, detail=None):
    checks.append({"check": name, "pass": bool(passed), "detail": detail})
def read_json(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))

check("22-design-documents", len(list((ROOT / "docs").glob("[0-9][0-9]-*.md"))) == 22)
for path in EVIDENCE.glob("g0_*.py"):
    ast.parse(path.read_text(encoding="utf-8"))
check("verification-scripts-parse", True)
broken = []
for path in [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "CODEX-START.md", *(ROOT / "docs").glob("*.md"), *EVIDENCE.glob("*.md")]:
    for ref in re.findall(r"\[[^\]]*\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
        if re.match(r"[a-zA-Z]+://", ref) or ref.startswith("#"):
            continue
        target = ref.split("#", 1)[0]
        if target and not (path.parent / target).exists():
            broken.append({"file": str(path.relative_to(ROOT)), "link": ref})
check("local-markdown-links", not broken, broken)

for name in ["G0-local-bm.json", "G0-apm-adversarial.json"]:
    result = read_json(name)
    check(name, all(c["status"] == "Pass" for c in result["checks"]), len(result["checks"]))
first = read_json("G0-local-schema-git-bm.json")
subset = [c for c in first["checks"] if c["check"].startswith(("schema:", "git:", "gap:"))]
check("schema-git-only-from-initial-report", all(c["status"] == "Pass" for c in subset), len(subset))
apm = read_json("G0-apm.json")
check("apm-dry-frozen-owner", apm["dry_exit"] == apm["install_exit"] == apm["frozen_exit"] == 0 and
      apm["dry_no_target_writes"] and apm["frozen_byte_identical"] and apm["manual_agents_preserved"])
mcp = read_json("G0-mcp.json")
check("real-stdio-bm-and-dummy", mcp["full"]["tool_count"] == 12 and mcp["proxy"]["tool_count"] == 3 and
      not mcp["bm"]["read"]["is_error"])
check("proxy-negative-results", [c["result"]["is_error"] for c in mcp["proxy"]["calls"]] == [False, False, False, True, True])
boundary = read_json("G0-bm-boundary.json")
check("bm-existing-outside-files-denied", boundary["outside_file_exists"] and
      all(boundary[k]["exit_code"] != 0 and not boundary[k]["sentinel_leaked"] for k in ["relative", "absolute"]) and
      not boundary["restricted_mcp_cross_project"]["sentinel_leaked"])
check("raw-bm-draft-visibility-recorded", boundary["raw_bm_draft_search"]["results"] > 0)
check("mcp-bytes-not-token-claim", mcp["full"]["schema_json_bytes"] == 5835 and mcp["proxy"]["schema_json_bytes"] == 1446)
replay = read_json("G0-obsidian-canonical-replay.json")
check("obsidian-bm-git-replay", len(replay["checks"]) == 10 and all(c["status"] == "Pass" for c in replay["checks"]))
check("obsidian-initial-failure-retained", any(c["status"] == "Fail" for c in read_json("G0-obsidian-loop.json")["checks"]))
ui = read_json("Obsidian-ui-observation.json")
check("actual-obsidian-ui-observation", ui["observed_revision_2"] and ui["observed_marker"] and ui["observed_wikilink"])

sandbox = read_json("G0-sandbox.json")
sandbox_checks = [c for run in sandbox["runs"] for c in run["result"]["checks"]]
check("sandbox-kernel-scoped-evidence", len(sandbox_checks) == 68 and sandbox["failed_runs"] == 0 and
      all(c["status"] == "Pass" for c in sandbox_checks))
apm_boundary = read_json("G0-apm-boundary.json")["checks"]
check("apm-instruction-lifecycle-ownership", len(apm_boundary) == 10 and all(c["status"] == "Pass" for c in apm_boundary))
wire = read_json("G0-codex-wire-summary.json")["runs"]
check("real-cli-request-schema-only", [r["mcp_tool_count"] for r in wire] == [12, 3] and
      all(r["exit_code"] == 0 and not r["authorization_present"] and r["fallback_metadata_warning"] for r in wire))
legacy = read_json("G0-bm-legacy.json")
check("bm-sdk-legacy-and-auto", [r["mode"] for r in legacy] == ["legacy", "auto"] and
      all(r["ok"] and r["tool_count"] == 12 for r in legacy))
check("direct-bm-failure-retained", all(read_json(name)["runs"][0]["exit_code"] != 0 for name in
      ["G0-codex-bm-wire.json", "G0-codex-bm-module-wire.json"]))
traced = read_json("G0-codex-bm-trace-wire.json")["runs"][0]
check("diagnostic-bm-request-only", traced["exit_code"] == 0 and len(traced["requests"]) == 1)
live = read_json("G0-codex-live-bm-trace.json")
check("model-timeout-not-passed", live["exit_code"] == -1 and
      any(e["type"] == "error" and "timed out" in e["message"] for e in live["events"]) and
      not any(e["type"] == "turn.completed" for e in live["events"]))
harness = read_json("G0-harness-results.json")
check("new-harness-smoke-records", len(harness["checks"]) == 18 and harness["failed"] == 0 and
      all(c["status"] == "Pass" for c in harness["checks"]))

bad_hashes = []
for item in read_json("sources/artifacts.json"):
    if "file" in item:
        path = ROOT / item["file"]
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            bad_hashes.append(item["file"])
check("downloaded-release-artifact-hashes", not bad_hashes, bad_hashes)
report = (EVIDENCE / "G0-REPORT.md").read_text(encoding="utf-8")
check("initial-blocked-report-retained", "G0：Blocked" in report and "不得进入 KCE-004" in report)
gate = (EVIDENCE / "G0-GATE-20261130.md").read_text(encoding="utf-8")
check("current-gate-is-development-only", "限定放行 KCE-004" in gate and "不是产品发布" in gate)
snapshot = read_json("G0-input-snapshot.json")
check("g0-snapshot-does-not-claim-product-acceptance", snapshot["kind"] == "g0-input-content-snapshot" and
      not any(item["path"].startswith("packages/") for item in snapshot["files"]))
registration = read_json("AWR-registration.json")
check("awr-registration-connected", any(p.get("state") == "connected" and p.get("name") == "knowledge-capability-engine" for p in registration["projects"]))
checkpoint = read_json("AWR-session-checkpoint.json")
check("awr-real-checkpoint", checkpoint["exit_code"] == 0 and checkpoint["result"].get("ok"))

baseline = []
with zipfile.ZipFile(ROOT / "knowledge-capability-engine-v0.1.zip") as archive:
    for name in archive.namelist():
        if not name.endswith("/"):
            baseline.append({"path": name.split("/", 1)[1], "sha256": hashlib.sha256(archive.read(name)).hexdigest()})
(EVIDENCE / "G0-input-baseline.json").write_text(json.dumps({"zip_sha256": hashlib.sha256((ROOT / "knowledge-capability-engine-v0.1.zip").read_bytes()).hexdigest(), "files": baseline}, ensure_ascii=False, indent=2), encoding="utf-8")

result = {"verified_at": datetime.now(timezone.utc).isoformat(), "scope": "G0 deliverable/evidence consistency only, NOT G0/product acceptance", "checks": checks,
          "failed": sum(not c["pass"] for c in checks)}
(EVIDENCE / "G0-delivery-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
raise SystemExit(1 if result["failed"] else 0)
