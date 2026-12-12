"""Check recorded Harness smoke results; never equate exit zero with success."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent
ROOT = EVIDENCE.parents[1]
checks = []
def load(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))
def check(name, passed, detail=None):
    checks.append({"check": name, "status": "Pass" if passed else "Fail", "detail": detail})
def calls(record):
    return [e["item"] for e in record["events"] if e.get("type") == "item.completed" and
            e.get("item", {}).get("type") == "mcp_tool_call"]
def final_text(record):
    return [e["item"]["text"] for e in record["events"] if e.get("type") == "item.completed" and
            e.get("item", {}).get("type") == "agent_message"][-1]
def usage(record):
    return [e["usage"] for e in record["events"] if e.get("type") == "turn.completed"][-1]

probe = [json.loads(line) for line in (EVIDENCE / "G0-bm-process-direct.jsonl").read_text().splitlines()]
check("native-failure-traced-to-banner", any(v.get("stage") == "exit" and
      "log_server_banner" in v.get("traceback", "") and "Invalid argument" in v.get("message", "") for v in probe))
wire = load("G0-codex-bm-no-banner-wire.json")["runs"][0]
check("direct-bm-native-banner-setting", wire["exit_code"] == 0 and len(wire["requests"]) == 1 and
      any(t.get("name") == "mcp__kce" and len(t["tools"]) == 12 for t in wire["requests"][0]["tools"]))
scripted = load("G0-codex-bm-read-wire.json")["runs"][0]
outputs = [v for r in scripted["requests"] for v in r["synthetic_tool_outputs"]]
check("deterministic-cli-dispatch", scripted["exit_code"] == 0 and len(outputs) == 1 and
      "KB-G0-OBSIDIAN-001" in outputs[0]["output"])

native = load("G0-codex-live-bm-native.json")
bm_calls = calls(native)
check("real-model-bm-read-only", native["exit_code"] == 0 and len(bm_calls) == 1 and
      bm_calls[0]["tool"] == "bm_read" and bm_calls[0]["status"] == "completed" and bm_calls[0]["error"] is None)
actual = bm_calls[0]["result"]["structured_content"]
meta = actual["frontmatter"]
replay = load("G0-obsidian-canonical-replay.json")
check("same-vault-id-revision-sources-hash", meta["id"] == replay["note_id"] and
      meta["revision"] == replay["note_revision"] and meta["sources"] == replay["source_refs"] and
      actual["checksum"] == replay["note_sha256"] and "G0_OBSIDIAN_UI_EDIT_20261129" in actual["content"])
check("synthetic-note-remained-unchanged", hashlib.sha256((ROOT / "runtime/g0/obsidian-loop/vault-c/G0 Obsidian Loop.md").read_bytes()).hexdigest() == replay["note_sha256"])
check("real-model-correct-final-fields", json.loads(final_text(native)) == {
    "id": replay["note_id"], "revision": 2, "source_refs": ["SRC-DEMO-001"], "draft_status": "draft", "marker_present": True})

metrics = []
for mode, expected in [("full", ["dummy_00"]), ("proxy", ["discover", "describe", "execute"])]:
    denied = load("G0-codex-live-" + mode + ".json")
    check(mode + "-approval-denial-retained", denied["exit_code"] == 0 and any(
          c["status"] == "failed" and "requires approval" in c.get("error", {}).get("message", "") for c in calls(denied)))
    record = load("G0-codex-live-" + mode + "-readonly.json")
    invoked = calls(record)
    check(mode + "-actual-tool-sequence", record["exit_code"] == 0 and [c["tool"] for c in invoked] == expected and
          all(c["status"] == "completed" and c["error"] is None for c in invoked))
    check(mode + "-actual-result", final_text(record).strip() == "2" and
          invoked[-1]["result"]["structured_content"]["result"] == 2)
    metrics.append({"mode": mode, "tool_calls": len(invoked), "elapsed_seconds": record["elapsed_seconds"], "usage": usage(record)})

dsh = load("G0-dsh-probe.json")
expected_counts = {"full": 12, "proxy": 3, "bm": 12}
for run in dsh["runs"]:
    value = run["result"]
    expected = (not value["ok"] and value["stage"] == "connect") if run["name"] == "missing-command" else (
        value["ok"] and not value["truncated"] and len(value["toolNames"]) == expected_counts[run["name"]])
    check("dsh-probe-" + run["name"], expected and value["closeConfirmed"] and not value.get("cleanupError"))
source_index = load("G0-dsh-runtime-source-index.json")
check("installed-dsh-source-hashes", all(hashlib.sha256((ROOT / item["file"]).read_bytes()).hexdigest() == item["sha256"] for item in source_index))

record = {"verified_at": datetime.now(timezone.utc).isoformat(), "checks": checks,
          "failed": sum(c["status"] != "Pass" for c in checks), "composer_smoke": metrics,
          "bm_usage": usage(native), "scope": "Recorded synthetic smoke correctness only. Not A03/A12/A13 product acceptance. Total task input sums include repeated turns, cache and client context; no isolated schema token attribution or savings claim."}
(EVIDENCE / "G0-harness-results.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(record, ensure_ascii=False, indent=2))
raise SystemExit(bool(record["failed"]))
