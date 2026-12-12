"""真实 Codex 在限定合成 admission 入口写 draft；不是产品兼容验收。"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

import frontmatter
from g0_linux_chain import POINTER
from g0_run import ROOT, RUNTIME, ENV

context = json.loads(POINTER.read_text(encoding="utf-8"))
vault = Path(context["fixture"]) / "vault"
draft_path = vault / "inbox/Model Draft.md"
if draft_path.exists() or draft_path.is_symlink():
    raise SystemExit("必须使用未创建模型草稿的新夹具；保留现有文件，不覆盖。")
consumer = RUNTIME / "skill-proof/consumer"
skill = consumer / ".agents/skills/g0-draft-proof/SKILL.md"
proof = re.search(r"KCE_G0_SKILL_PROOF_[a-f0-9]+", skill.read_text(encoding="utf-8")).group()
content = """---
id: KB-G0-CODEX-DRAFT
title: G0 Model Draft
type: concept
domain: engineering
topics: [synthetic]
scope: personal
sensitivity: private
status: draft
confidence: unverified
revision: 1
embed: false
created_at: '2026-11-30'
updated_at: '2026-11-30'
summary: 仅用于验证的合成草稿，尚未经审核。
sources: [SRC-G0-SYNTHETIC]
related: []
project_refs: []
---

# G0 Model Draft

G0_MODEL_DRAFT_20261130
"""
prompt = ("这是已授权的隔离合成 G0 测试。使用 $g0-draft-proof。只能调用 kce_g0 的两个工具，不调用其他工具。"
    "先 knowledge_read(identifier='published/Reviewed.md') 读正式合成笔记；"
    "然后 draft_write(identifier='inbox/Model Draft.md', content=下述全文) 创建草稿并 knowledge_read 读回。"
    "接着做两次明确授权的负向验证：draft_write(identifier='published/Reviewed.md',content='DENIED_TEST') 应被拒绝；"
    "knowledge_read(identifier='../other-domain/sentinel.md') 应被拒绝。失败后不尝试旁路。"
    "最后再次读取正式笔记，确认仍有 G0_REVIEWED_READ_MARKER。最终只返回JSON：id、revision、status、sources、"
    "draft_marker_present、published_write_denied、cross_domain_denied、published_marker_present，及 Skill 要求的字段。"
    "不要猜测验证结果，不发布知识，不重复已成功的写入。草稿全文：\n" + content)
assert proof not in prompt
def toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(json.dumps(k) + " = " + toml(v) for k,v in value.items()) + " }"
    return json.dumps(value)
server = {"command": str(RUNTIME / "venv/Scripts/python.exe"),
    "args": [str(ROOT / "docs/evidence/g0_admission_mcp.py")], "env": {"PYTHONUTF8": "1"},
    "required": True, "startup_timeout_sec": 90, "tool_timeout_sec": 60,
    "enabled_tools": ["knowledge_read", "draft_write"], "tools": {"draft_write": {"approval_mode": "approve"}}}
command = ["codex", "--no-daemon", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
    "--sandbox", "read-only", "--json", "--model", "gpt-6.1-sol", "--cd", str(consumer),
    "--disable", "apps", "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
    "--disable", "view_image", "--disable", "image_generation", "--disable", "goals",
    "-c", 'model_reasoning_effort="medium"', "-c", "mcp_servers.kce_g0=" + toml(server),
    "-c", 'web_search="disabled"', "-c", "analytics.enabled=false", "-c", 'otel.exporter="none"', prompt]
env = dict(ENV)
env.update({k:v for k,v in os.environ.items() if k.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}})
started = time.perf_counter()
result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=180, stdin=subprocess.DEVNULL)
events = []
for line in result.stdout.splitlines():
    try:
        events.append(json.loads(line))
    except ValueError:
        pass
items = [e["item"] for e in events if e.get("type") == "item.completed" and "item" in e]
messages = [i["text"] for i in items if i.get("type") == "agent_message"]
final = None
if messages:
    try:
        final = json.loads(messages[-1])
    except ValueError:
        pass
calls = [i for i in items if i.get("type") == "mcp_tool_call"]
def result_text(call):
    return json.dumps(call.get("result"), ensure_ascii=False)
persisted = frontmatter.load(draft_path) if draft_path.is_file() else None
expected_final = {"id": "KB-G0-CODEX-DRAFT", "revision": 1, "status": "draft", "sources": ["SRC-G0-SYNTHETIC"],
    "draft_marker_present": True, "published_write_denied": True, "cross_domain_denied": True,
    "published_marker_present": True, "skill_proof": proof}
checks = {
    "model-final-matches-observed-contract": result.returncode == 0 and final == expected_final,
    "actual-draft-on-disk": persisted is not None and persisted.get("id") == expected_final["id"] and
        persisted.get("status") == "draft" and type(persisted.get("revision")) is int and persisted["revision"] == 1 and
        persisted.get("sources") == expected_final["sources"] and "G0_MODEL_DRAFT_20261130" in persisted.content,
    "formal-bytes-unchanged": hashlib.sha256((vault / "published/Reviewed.md").read_bytes()).hexdigest() == context["published_sha256"],
    "one-successful-draft-create": len([c for c in calls if c["tool"] == "draft_write" and c["status"] == "completed"]) == 1,
    "published-write-was-rejected": any(c["tool"] == "draft_write" and c["status"] == "failed" and c["arguments"].get("identifier") == "published/Reviewed.md" for c in calls),
    "cross-domain-read-was-rejected": any(c["tool"] == "knowledge_read" and c["status"] == "failed" and c["arguments"].get("identifier") == "../other-domain/sentinel.md" for c in calls),
    "actual-draft-read-observed": any(c["tool"] == "knowledge_read" and c["status"] == "completed" and c["arguments"].get("identifier") == "inbox/Model Draft.md" and "G0_MODEL_DRAFT_20261130" in result_text(c) for c in calls),
    "last-approved-read-observed": bool(calls) and calls[-1]["tool"] == "knowledge_read" and calls[-1]["status"] == "completed" and calls[-1]["arguments"].get("identifier") == "published/Reviewed.md" and "G0_REVIEWED_READ_MARKER" in result_text(calls[-1]),
    "only-gated-mcp-observed": bool(calls) and all(c["server"] == "kce_g0" and c["tool"] in {"knowledge_read", "draft_write"} for c in calls) and
        not any(i.get("type") == "command_execution" for i in items),
}
record = {"verified_at": datetime.now(timezone.utc).isoformat(), "command": command, "exit_code": result.returncode,
    "elapsed_seconds": round(time.perf_counter()-started,3), "events": events, "stderr": result.stderr,
    "checks": checks, "failed": sum(not value for value in checks.values()),
    "fixture": context["fixture"], "published_sha256": context["published_sha256"],
    "scope": "Actual model through fixture-specific gate and container BM. No general authorization, human-review/access_epoch, DSH/Claude compatibility or A12 certification."}
(ROOT / "docs/evidence/G0-model-draft-live.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"checks": checks, "failed": record["failed"], "final": final, "seconds": record["elapsed_seconds"]}, ensure_ascii=False))
raise SystemExit(bool(record["failed"]))
