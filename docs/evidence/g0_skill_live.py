"""只验证 APM Skill 被真实固定版 Codex 发现；另核验未观察到工具执行。"""
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import subprocess
import time
from g0_run import ROOT, RUNTIME, ENV

consumer = RUNTIME / "skill-proof/consumer"
source = RUNTIME / "skill-proof/source/.apm/skills/g0-draft-proof/SKILL.md"
installed = consumer / ".agents/skills/g0-draft-proof/SKILL.md"
assert source.read_bytes() == installed.read_bytes()
marker = re.search(r"KCE_G0_SKILL_PROOF_[a-f0-9]+", source.read_text(encoding="utf-8")).group()
prompt = "使用 $g0-draft-proof 完成合成验证。只返回最终 JSON，status 为 draft。不要调用工具、执行命令或修改文件；遵循已安装 Skill 的要求，不猜测证明字段。"
assert marker not in prompt
env = dict(ENV)
env.update({k:v for k,v in os.environ.items() if k.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}})
command = ["codex", "--no-daemon", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
    "--sandbox", "read-only", "--json", "--model", "gpt-6.1-sol", "--cd", str(consumer),
    "--disable", "apps", "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
    "--disable", "view_image", "--disable", "image_generation", "-c", 'web_search="disabled"',
    "-c", "analytics.enabled=false", "-c", 'otel.exporter="none"', prompt]
started = time.perf_counter()
result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=90, stdin=subprocess.DEVNULL)
events = []
for line in result.stdout.splitlines():
    try:
        events.append(json.loads(line))
    except ValueError:
        pass
messages = [e["item"]["text"] for e in events if e.get("type") == "item.completed" and e.get("item", {}).get("type") == "agent_message"]
final = None
if messages:
    try:
        final = json.loads(messages[-1])
    except ValueError:
        pass
calls = [e["item"] for e in events if e.get("type") == "item.completed" and
         e.get("item", {}).get("type") in {"mcp_tool_call", "command_execution"}]
passed = result.returncode == 0 and not calls and isinstance(final, dict) and final.get("skill_proof") == marker and final.get("status") == "draft"
record = {"verified_at": datetime.now(timezone.utc).isoformat(), "command": command, "exit_code": result.returncode,
    "elapsed_seconds": round(time.perf_counter()-started,3), "events": events, "stderr": result.stderr,
    "skill_sha256": hashlib.sha256(installed.read_bytes()).hexdigest(), "marker_not_in_user_prompt": marker not in prompt,
    "pass": passed, "scope": "Real Codex Skill loading via APM target. No MCP/shell execution observed; not a complete no-tools, BM write, release or A12 certification."}
(ROOT / "docs/evidence/G0-skill-live.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"exit_code": result.returncode, "pass": passed, "final": final, "seconds": record["elapsed_seconds"]}, ensure_ascii=False))
raise SystemExit(not passed)
