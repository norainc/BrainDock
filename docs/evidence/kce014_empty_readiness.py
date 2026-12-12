"""全新空合成项目的实际公开就绪/显式索引复验，不改旧现场。"""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError


async def main():
    suffix = sys.argv[1] if len(sys.argv) > 1 else "initial"
    assert suffix.replace("-", "").isalnum()
    destination = ROOT / ("docs/evidence/KCE-014-empty-readiness-20261202.json" if suffix == "initial"
        else "docs/evidence/KCE-014-empty-readiness-"+suffix+"-20261202.json")
    assert not destination.exists()
    base = ROOT / "runtime/kce014" / ("empty-readiness-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    vault = base / "vault"
    vault.mkdir(parents=True)
    backend = BasicMemoryCLI(vault, base / "bm")
    checks, records = {}, []
    for phase in ("before-index", "after-index"):
        if phase == "after-index":
            await backend.index()
        async with backend.connect() as client:
            data = await client._call("bm_project", dict(command="recent", since="1d", items=["note"], page=1, page_size=1))
            payload = data["result"] if set(data) == {"result"} else data
            assert isinstance(payload, dict)
            row = dict(phase=phase, fields=sorted(payload), has_guidance="guidance" in payload,
                result_count=len(payload.get("results", [])))
            try:
                await client.ready()
                row["ready"] = True
            except KCEError as error:
                row.update(ready=False, error_code=error.code)
            records.append(row)
    checks["empty_project_before_explicit_index_is_ready"] = records[0]["ready"] and records[0]["result_count"] == 0
    checks["indexed_empty_is_ready"] = records[1]["ready"] and not records[1]["has_guidance"] and records[1]["result_count"] == 0
    checks["no_markdown_created"] = not list(vault.rglob("*.md"))
    nonempty = base / "unindexed-vault"
    (nonempty / "wiki").mkdir(parents=True)
    (nonempty / "wiki/unindexed.md").write_text("# Synthetic readiness only\n\nUnreviewed fixture, no secrets.\n", encoding="utf-8")
    pending = BasicMemoryCLI(nonempty, base / "unindexed-bm")
    async with pending.connect() as client:
        captured = []
        original = client._call
        async def observe(tool, arguments):
            data = await original(tool, arguments)
            captured.append(data)
            return data
        client._call = observe
        refused = None
        try:
            await client.ready()
        except KCEError as error:
            refused = error.code
        assert len(captured) == 1
        data = captured[0]
        payload = data["result"] if set(data) == {"result"} else data
        checks["nonempty_unindexed_guidance_observed"] = isinstance(payload, dict) and "guidance" in payload
        checks["same_actual_guidance_reply_refused"] = checks["nonempty_unindexed_guidance_observed"] and refused == "UNAVAILABLE"
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(base), checks=checks, records=records,
        scope="实际新空项目及显式官方index；非空项目透明包装同一次ready公开回执，不假设两次调用间索引状态不变。不自动初始化知识/批准，不是性能或生产隔离认证")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps(result))
    assert all(checks.values())


if __name__ == "__main__":
    asyncio.run(main())
