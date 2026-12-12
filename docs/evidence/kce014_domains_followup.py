"""复用本轮双域沙箱：实际capture、draft拒读及A撤权后B继续可读。"""
import asyncio
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
import kce014_domains_os as topology
from g0_run import ENV
from mcp import Client, StdioServerParameters


async def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "initial"
    assert phase.replace("-", "").isalnum()
    suffix = "" if phase == "initial" else "-"+phase
    destination = ROOT / ("docs/evidence/KCE-014-domains-followup"+suffix+"-20261202.json")
    assert not destination.exists()
    source = ROOT / ("docs/evidence/KCE-014-domains-os"+suffix+"-20261202.json")
    prior = json.loads(source.read_bytes())
    assert prior["failed"] == 0
    topology.VOLUMES = prior["volumes"]
    meta = {row["suffix"]: row["result"]["meta"] for row in prior["stages"] if row["stage"] == "bootstrap"}
    checks, records = {}, []
    for suffix in ("a", "b"):
        args = [*topology.common(suffix, "gateway"), "python", "-I", "-B", "/app/scripts/kce-mcp.py", "--config", "/domain/deployment.yaml"]
        async with Client(StdioServerParameters(command="docker", args=args, env=ENV), mode="legacy", read_timeout_seconds=180) as client:
            async def call(name, arguments):
                result = await client.call_tool(name, arguments)
                payload = result.structured_content
                assert isinstance(payload, dict)
                records.append(dict(domain=suffix, tool=name, result=result.model_dump(mode="json")))
                return payload
            own = await call("kb_read", dict(id=meta[suffix]["approved"]["id"]))
            checks[suffix+"-state-after-a-revocation"] = (not own["ok"] and own["error"]["code"] == "FORBIDDEN") if suffix == "a" else own["ok"] and meta["b"]["marker"] in own["data"]["content"]
            identifier = "KB-KCE014-CAPTURE-"+suffix.upper()
            content = ("---\nid: "+identifier+"\ntitle: Synthetic captured draft\ntype: concept\ndomain: engineering\n"
                "topics: []\nscope: public\nsensitivity: public\nstatus: draft\nconfidence: unverified\nrevision: 1\n"
                "created_at: '2026-12-02'\nupdated_at: '2026-12-02'\nsummary: Synthetic only\nsources: [SRC-SYNTHETIC]\n"
                "related: []\nproject_refs: []\nembed: false\n---\n\nKCE014_CAPTURE_"+suffix.upper()+"_PUBLIC")
            captured = await call("kb_capture", dict(content=content))
            checks[suffix+"-actual-capture-materialized"] = captured["ok"] and captured["data"]["status"] == "draft" and captured["data"]["state"] == "persisted"
            denied = await call("kb_read", dict(id=identifier))
            checks[suffix+"-captured-draft-not-authorized"] = not denied["ok"] and denied["error"]["code"] == "FORBIDDEN"
            searched = await call("kb_search", dict(query="KCE014_CAPTURE_"+suffix.upper()+"_PUBLIC"))
            checks[suffix+"-captured-draft-not-indexed-formally"] = searched["ok"] and not searched["data"]["hits"]
    report = dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), fixture=prior["fixture"], checks=checks, records=records,
        failed=sum(not value for value in checks.values()), scope="同机双Linux沙箱：补全六工具中的capture实测、draft拒读、A撤权后B实际继续读；不扩大到真实模型/Windows或第二硬件")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(report=str(destination), checks=len(checks), failed=report["failed"])))
    assert report["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
