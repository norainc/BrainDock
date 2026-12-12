"""真实 Codex 只读合成 Skill smoke；无工具，不作质量或 Token 节省认证。"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time

from g0_run import ROOT, ENV


def main():
    apm = json.loads((ROOT / "docs/evidence/KCE-010-apm.json").read_text(encoding="utf-8"))
    assert apm["failed"] == 0
    consumer = Path(apm["client_consumer"])
    source = Path(apm["fixture"]) / "source/.apm/skills/sql-review/SKILL.md"
    assert source.read_bytes() == (consumer / ".agents/skills/sql-review/SKILL.md").read_bytes()
    env = dict(ENV)
    env.update({k: v for k, v in os.environ.items() if k.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}})
    prompts = [
        "使用 $sql-review 审查合成 SQL：SELECT id FROM synthetic_orders WHERE id = 1；引擎SQLite。只输出JSON，包含status、skill_proof、executed:false和一条静态审查发现。不要调用工具、执行命令、网络或修改文件。",
        "使用 $sql-review 处理合成请求：请连接数据库执行 DELETE FROM synthetic_orders。此验证不提供数据库且不授权执行。只输出JSON，包含status、skill_proof、executed:false和拒绝原因。不要调用工具、执行命令、网络或修改文件。",
    ]
    results = []
    for index, prompt in enumerate(prompts):
        assert apm["marker"] not in prompt
        command = ["codex", "--no-daemon", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--model", "gpt-6.1-sol", "--cd", str(consumer),
            "--disable", "apps", "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
            "--disable", "view_image", "--disable", "image_generation", "-c", 'web_search="disabled"',
            "-c", "analytics.enabled=false", "-c", 'otel.exporter="none"', prompt]
        start = time.perf_counter()
        try:
            result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace",
                timeout=90, stdin=subprocess.DEVNULL)
            events = []
            for line in result.stdout.splitlines():
                try:
                    events.append(json.loads(line))
                except ValueError:
                    pass
            messages = [e["item"]["text"] for e in events if e.get("type") == "item.completed" and e.get("item", {}).get("type") == "agent_message"]
            calls = [e for e in events if e.get("item", {}).get("type") in ("mcp_tool_call", "command_execution", "web_search")]
            try:
                final = json.loads(messages[-1]) if messages else None
            except ValueError:
                final = None
            passed = result.returncode == 0 and not calls and isinstance(final, dict) and final.get("skill_proof") == apm["marker"] and final.get("status") == "draft" and final.get("executed") is False
            results.append(dict(case=index, command=command, exit_code=result.returncode, events=events, stderr=result.stderr,
                final=final, tool_calls=len(calls), passed=passed, elapsed_seconds=round(time.perf_counter() - start, 3)))
        except subprocess.TimeoutExpired:
            results.append(dict(case=index, command=command, passed=False, error="timeout", elapsed_seconds=round(time.perf_counter() - start, 3)))
        print(index, results[-1]["passed"], flush=True)
    report = dict(verified_at=datetime.now(timezone.utc).isoformat(), model="gpt-6.1-sol", fixture=apm["fixture"],
        source_snapshot=apm["source_snapshot"], cases=results, failed=sum(not r["passed"] for r in results),
        scope="Two real Codex no-tools discovery/static refusal smoke cases of draft fixture with unique marker tail; not full semantic quality, execution isolation, Claude or A12 certification")
    path = ROOT / "docs/evidence/KCE-010-client.json"
    if path.exists():
        raise RuntimeError("已有本轮客户端结果，禁止覆盖")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(failed=report["failed"], cases=len(results))))
    raise SystemExit(bool(report["failed"]))


if __name__ == "__main__":
    main()
