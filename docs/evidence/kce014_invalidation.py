"""当前实际stdio的全部知识章节与工具策略失效；仅本轮合成夹具。"""
import asyncio
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.harness import TOOL_SCHEMAS
from kce_core.publication.authority import PublicationAuthority
from mcp import Client, StdioServerParameters


def source_manifest():
    files = sorted(
        [path for path in (ROOT / "packages/kce_core").rglob("*.py")]
        + [path for path in (ROOT / "specs").rglob("*.json")]
        + [ROOT / "scripts/kce-mcp.py", Path(__file__), EVIDENCE / "kce014_live.py",
           EVIDENCE / "kce012_live.py"]
    )
    manifest = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in files}
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return manifest, hashlib.sha256(encoded).hexdigest()


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-report", default="KCE-014-live-secured-20261202.json")
    parser.add_argument("--output-suffix", default="20261202")
    args = parser.parse_args()
    assert re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", args.output_suffix)
    source = Path(args.source_report)
    if not source.is_absolute():
        source = EVIDENCE / source
    source = source.resolve()
    assert source.is_relative_to(EVIDENCE.resolve()) and source.is_file()
    return source, args.output_suffix


async def main():
    source, suffix = parse_args()
    destination = EVIDENCE / f"KCE-014-invalidation-{suffix}.json"
    assert not destination.exists()
    live = json.loads(source.read_bytes())
    assert live["failed"] == 0
    assert all(check.get("passed") is True for check in live.get("checks", []))
    base = Path(live["fixture"])
    authority = PublicationAuthority(base / "vault", "synthetic-harness")
    identifier = live["model_asset"]["id"]
    assert authority.lookup(identifier) is not None
    policy_path = base / "deployment.harness.json"
    policy = json.loads(policy_path.read_bytes())
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    source_files_before, source_tree_sha256_before = source_manifest()
    checks, records = [], []
    async with Client(StdioServerParameters(**live["transport"]), mode="legacy", read_timeout_seconds=120) as client:
        tools = await client.list_tools()
        checks.append(dict(name="only-six-tools", passed={tool.name for tool in tools.tools} == set(TOOL_SCHEMAS)))
        async def call(name, args):
            result = await client.call_tool(name, args)
            payload = result.structured_content
            assert isinstance(payload, dict)
            records.append(dict(tool=name, result=result.model_dump(mode="json")))
            return payload, json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
        for section in ("quick", "detail", "evidence", "full"):
            payload, _ = await call("kb_read", dict(id=identifier, section=section))
            checks.append(dict(name="approved-"+section, passed=payload["ok"] and payload["data"]["id"] == identifier))
        payload, _ = await call("kb_search", dict(query="harnessprobe"))
        checks.append(dict(name="approved-search", passed=payload["ok"] and any(hit["id"] == identifier for hit in payload["data"]["hits"])))
        authority.revoke(identifier, expected_revision=1)
        for section in ("quick", "detail", "evidence", "full"):
            payload, serialized = await call("kb_read", dict(id=identifier, section=section))
            checks.append(dict(name="revoked-"+section+"-both-output-forms", passed=not payload["ok"] and payload["error"]["code"] == "FORBIDDEN"
                               and "KCE012_READ_PROOF" not in serialized and "harnessprobe" not in serialized))
        payload, serialized = await call("kb_search", dict(query="harnessprobe"))
        checks.append(dict(name="revoked-search-both-output-forms", passed=payload["ok"] and not payload["data"]["hits"]
                           and "KCE012_READ_PROOF" not in serialized))
        plan, _ = await call("cap_compose", dict(task="harnessproof"))
        checks.append(dict(name="plan-before-policy-revoke", passed=plan["ok"] and bool(plan["data"]["plan_id"])))
        # 原子替换本轮合成策略；保留撤销，不自动复活旧审批。
        revoked_policy = policy | dict(allowed_tools=[], access_epoch=policy["access_epoch"]+1)
        temporary = base / "kce014-revoked-policy.json"
        with temporary.open("x", encoding="utf-8") as file:
            json.dump(revoked_policy, file)
        temporary.replace(policy_path)
        arguments = dict(kb_read=dict(id=identifier), kb_search=dict(query="harnessprobe"), kb_capture=dict(content="synthetic"),
            cap_discover=dict(task="harnessproof"), cap_compose=dict(task="harnessproof"),
            cap_describe=dict(plan_id=plan["data"]["plan_id"], capability_id="skill.synthetic", version="0.1.0"))
        for name, args in arguments.items():
            payload, serialized = await call(name, args)
            checks.append(dict(name="policy-revoked-"+name, passed=not payload["ok"] and payload["error"]["code"] == "FORBIDDEN"
                               and "KCE012_CAPABILITY_PROOF" not in serialized and "KCE012_READ_PROOF" not in serialized))
        checks.append(dict(name="list-tools-no-stale-cache", passed=not (await client.list_tools()).tools))
    source_files_after, source_tree_sha256_after = source_manifest()
    source_unchanged = (source_files_before == source_files_after
                        and source_tree_sha256_before == source_tree_sha256_after
                        and hashlib.sha256(source.read_bytes()).hexdigest() == source_hash)
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), source=str(source), source_sha256=source_hash,
        source_files_sha256_before=source_files_before, source_tree_sha256_before=source_tree_sha256_before,
        source_files_sha256_after=source_files_after, source_tree_sha256_after=source_tree_sha256_after,
        source_unchanged=source_unchanged,
        fixture=str(base), checks=checks, records=records, failed=sum(not check["passed"] for check in checks),
        scope="当前实际stdio全部四知识章节/搜索和六工具整策略即时失效；text+structured两种输出，无模型/全OS出口/并发断电认证")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    print(json.dumps(dict(checks=len(checks), failed=report["failed"], source_unchanged=source_unchanged,
                          report=str(destination))))
    assert source_unchanged
    assert report["failed"] == 0


if __name__ == "__main__":
    asyncio.run(main())
