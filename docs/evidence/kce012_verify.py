"""复核本轮实际证据及当前代码输入；不重跑模型、不改历史证据。"""
import ast
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"


def read(name):
    return json.loads((EVIDENCE / name).read_text(encoding="utf-8"))


def main():
    output = EVIDENCE / "KCE-012-delivery-verification.json"
    assert not output.exists()
    ci = read("KCE-012-tests-final.json")
    assert ci["exit_code"] == 0 and ci["test_count"] == 183 and ci["input_unchanged"]
    assert "\nOK\n" in ci["stderr"] and "skipped=" not in ci["stderr"]
    for name, digest in ci["input_files"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
    source = [*sorted((ROOT / "packages/kce_core").rglob("*.py")), *sorted((ROOT / "tests").glob("test_*.py")),
        ROOT / "scripts/kce-mcp.py", *sorted(EVIDENCE.glob("kce012_*.py")), EVIDENCE / "kce012_dsh.mjs"]
    for path in source:
        if path.suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    checks = dict(ci183_no_skip=True, current_ci_inputs_match=True, python_sources_parse=True)
    for name, count in (("KCE-012-live-final.json", 19), ("KCE-012-codex-final.json", 9), ("KCE-012-dsh-final.json", 9),
                        ("KCE-012-awr-final.json", 7), ("KCE-012-cross.json", 6)):
        result = read(name)
        assert result["failed"] == 0 and len(result["checks"]) == count, name
        values = result["checks"].values() if isinstance(result["checks"], dict) else [r["passed"] for r in result["checks"]]
        assert all(values), name
        checks[name] = True
    live = read("KCE-012-live-final.json")
    model = read("KCE-012-codex-final.json")
    items = [e["item"] for e in model["events"] if e.get("type") == "item.completed"]
    calls = [i for i in items if i.get("type") == "mcp_tool_call"]
    assert len(calls) == 7 and all(c["server"] == "kce" for c in calls)
    messages = [i["text"] for i in items if i.get("type") == "agent_message"]
    final = json.loads(messages[-1])
    assert final == dict(id=live["model_asset"]["id"], revision=1, sources=["SRC-SYNTHETIC"], read_marker="KCE012_READ_PROOF",
        mode="recommendation_only", capability_marker="KCE012_CAPABILITY_PROOF", draft_status="draft", wrong_revision_denied=True, unreviewed_denied=True)
    read_data = calls[0]["result"]["structured_content"]["data"]
    assert read_data["checksum"] == live["model_asset"]["checksum"] and read_data["sources"] == final["sources"]
    assert calls[3]["result"]["structured_content"]["data"]["mode"] == "recommendation_only"
    checks["model_final_matches_actual_tool_identity_and_data"] = True
    dsh = read("KCE-012-dsh-final.json")
    assert dsh["probe"]["closeConfirmed"] and dsh["model_status"].startswith("Not tested")
    assert dsh["package_version"] == "0.2.2-rc.3" and dsh["sdk_version"] == "2.2.0"
    awr = read("KCE-012-awr-final.json")
    ended = [json.loads(c["stdout"]) for c in awr["commands"] if c["args"][:2] == ["session", "end"]]
    assert len(ended) == 2 and awr["commands"][-1]["args"][:2] == ["session", "end"]
    checks["dsh_model_unverified_and_awr_sessions_closed"] = True
    record = dict(checks=checks, failed=0, source_files={p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in source},
        limitations=["No actual human review or certified Windows/OS/whole-output/cloud policy enforcement", "Claude and DSH models/complete A03/A13/A14 not tested",
            "A06 full-task p95 failure and A12/G1/G2 gates remain unchanged", "Source SHA is a content snapshot, not Git commit"])
    with output.open("x", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), source_files=len(source), failed=0)))


if __name__ == "__main__":
    main()
