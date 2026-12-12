"""Inspect real Codex CLI requests against a local deterministic provider, no LLM."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time
import sys
from g0_run import ROOT, RUNTIME, ENV

if "--admission" in sys.argv and ("--bm" not in sys.argv or "--mcp-only" not in sys.argv or "--call-read" in sys.argv):
    raise SystemExit("--admission 必须同时指定 --bm --mcp-only，且不能组合 --call-read")

captures = []
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        payload = json.dumps({"object": "list", "data": [{"id": "gpt-6", "object": "model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # Intentionally do not retain prompts, HTTP header values, or account information.
        captures.append({"path": self.path, "model": body.get("model"), "tools": body.get("tools", []),
                         "stream": body.get("stream"), "authorization_present": "Authorization" in self.headers})
        if "--call-read" in sys.argv:
            captures[-1]["synthetic_tool_outputs"] = [v for v in body.get("input", [])
                if isinstance(v, dict) and v.get("type") == "function_call_output"]
        message = {"id": "msg_g0", "type": "message", "status": "completed", "role": "assistant",
                   "content": [{"type": "output_text", "text": "G0_LOCAL_TRANSPORT_PROBE_ONLY", "annotations": []}]}
        response = {"id": "resp_g0", "object": "response", "created_at": int(time.time()),
                    "status": "completed", "model": "gpt-6", "output": [message], "error": None}
        events = [
            {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}},
            {"type": "response.output_item.added", "output_index": 0, "item": {**message, "status": "in_progress", "content": []}},
            {"type": "response.content_part.added", "item_id": "msg_g0", "output_index": 0, "content_index": 0,
             "part": {"type": "output_text", "text": "", "annotations": []}},
            {"type": "response.output_text.delta", "item_id": "msg_g0", "output_index": 0, "content_index": 0,
             "delta": "G0_LOCAL_TRANSPORT_PROBE_ONLY", "logprobs": []},
            {"type": "response.output_text.done", "item_id": "msg_g0", "output_index": 0, "content_index": 0,
             "text": "G0_LOCAL_TRANSPORT_PROBE_ONLY", "logprobs": []},
            {"type": "response.output_item.done", "output_index": 0, "item": message},
            {"type": "response.completed", "response": response},
        ]
        if "--call-read" in sys.argv and len(captures) == 1:
            arguments = json.dumps({"identifier": "G0 Obsidian Loop.md", "project": "main",
                                    "include_frontmatter": True, "output_format": "json"})
            call = {"id": "fc_g0", "type": "function_call", "status": "completed", "call_id": "call_g0_read",
                    "namespace": "mcp__kce", "name": "bm_read", "arguments": arguments}
            events = [
                {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}},
                {"type": "response.output_item.added", "output_index": 0, "item": {**call, "status": "in_progress", "arguments": ""}},
                {"type": "response.function_call_arguments.delta", "item_id": "fc_g0", "output_index": 0, "delta": arguments},
                {"type": "response.function_call_arguments.done", "item_id": "fc_g0", "output_index": 0, "arguments": arguments},
                {"type": "response.output_item.done", "output_index": 0, "item": call},
                {"type": "response.completed", "response": {**response, "output": [call]}},
            ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for i, event in enumerate(events):
            event["sequence_number"] = i
            self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode())
        self.wfile.flush()

def names(node):
    found = []
    if isinstance(node, dict):
        if isinstance(node.get("name"), str):
            found.append(node["name"])
        for value in node.values():
            found += names(value)
    elif isinstance(node, list):
        for value in node:
            found += names(value)
    return found

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
workspace = RUNTIME / "codex-wire"
workspace.mkdir(exist_ok=True)
results = []
try:
    for mode in (["bm"] if "--bm" in sys.argv else ["full", "proxy"]):
        captures.clear()
        mcp_args = [str(ROOT / "docs/evidence/g0_dummy_mcp.py")] + (["--proxy"] if mode == "proxy" else [])
        mcp = {"command": str(RUNTIME / "venv/Scripts/python.exe"), "args": mcp_args, "required": True, "startup_timeout_sec": 20}
        if mode == "bm":
            mcp = {"command": str(RUNTIME / "venv/Scripts/bm.exe"), "args": ["mcp", "--project", "main"],
                   "env": {"BASIC_MEMORY_CONFIG_DIR": str(RUNTIME / "obsidian-loop/bm-c"),
                           "BASIC_MEMORY_HOME": str(RUNTIME / "obsidian-loop/vault-c"),
                           "BASIC_MEMORY_AUTO_UPDATE": "false"}, "required": True, "startup_timeout_sec": 30}
            if "--python-module" in sys.argv:
                mcp["command"] = str(RUNTIME / "venv/Scripts/python.exe")
                mcp["args"] = ["-m", "basic_memory.cli.main", "mcp", "--project", "main"]
            if "--trace" in sys.argv:
                mcp["command"] = str(RUNTIME / "venv/Scripts/python.exe")
                mcp["args"] = [str(ROOT / "docs/evidence/g0_bm_stdio_trace.py")]
            if "--process-probe" in sys.argv:
                mcp["command"] = str(RUNTIME / "venv/Scripts/python.exe")
                mcp["args"] = [str(ROOT / "docs/evidence/g0_bm_process_probe.py"), "direct"]
            if "--no-banner" in sys.argv:
                mcp["env"]["FASTMCP_SHOW_SERVER_BANNER"] = "false"
            if "--call-read" in sys.argv:
                mcp["enabled_tools"] = ["bm_read"]
            if "--admission" in sys.argv:
                mcp = {"command": str(RUNTIME / "venv/Scripts/python.exe"),
                    "args": [str(ROOT / "docs/evidence/g0_admission_mcp.py")], "required": True,
                    "startup_timeout_sec": 60, "enabled_tools": ["knowledge_read", "draft_write"],
                    "tools": {"draft_write": {"approval_mode": "approve"}}}
        # JSON strings/arrays are valid TOML values; table entries are authored explicitly.
        def toml(value):
            if isinstance(value, dict):
                return "{ " + ", ".join(json.dumps(k) + " = " + toml(v) for k, v in value.items()) + " }"
            return json.dumps(value)
        mcp_toml = toml(mcp)
        provider = '{name="KCE G0 local stub", base_url="http://127.0.0.1:' + str(server.server_port) + '/v1", wire_api="responses", requires_openai_auth=false, supports_websockets=false, request_max_retries=0, stream_max_retries=0}'
        args = ["codex", "--no-daemon", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--json", "--disable", "apps", "--cd", str(workspace),
                "-c", 'model_provider="kce-g0"', "-c", 'model="gpt-6"', "-c", "model_providers.kce-g0=" + provider,
                "-c", "mcp_servers.kce=" + mcp_toml, "-c", "web_search=\"disabled\"", "-c", "analytics.enabled=false",
                "-c", "otel.exporter=\"none\"", "Report the synthetic transport probe marker. Do not call any tool."]
        if "--call-read" in sys.argv:
            args[-1] = "Run the deterministic synthetic BM read transport probe, then report the probe marker."
        if "--mcp-only" in sys.argv:
            args[-1:-1] = ["--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
                           "--disable", "view_image", "--disable", "image_generation", "--disable", "goals"]
        started = time.perf_counter()
        try:
            result = subprocess.run(args, env=ENV, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
            exit_code, stdout, stderr = result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            exit_code, stdout, stderr = -1, "", "Local probe timeout; not a successful Harness test."
        record = {"mode": mode, "command": args, "exit_code": exit_code, "elapsed_seconds": round(time.perf_counter()-started,3),
                  "stdout": stdout, "stderr": stderr, "requests": list(captures)}
        results.append(record)
        print(mode, exit_code, "requests", len(captures), "synthetic names", [n for c in captures for n in names(c["tools"]) if "kce" in n or "dummy" in n])
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)
out = {"verified_at": datetime.now(timezone.utc).isoformat(), "runs": results,
       "scope": "Real CLI transport/schema inspection against a local deterministic stub. No model inference, token usage, quality, native ToolSearch call, or authenticated provider compatibility verified."}
filename = "G0-codex-bm-trace-wire.json" if "--trace" in sys.argv else ("G0-codex-bm-module-wire.json" if "--python-module" in sys.argv else ("G0-codex-bm-wire.json" if "--bm" in sys.argv else "G0-codex-wire.json"))
if "--process-probe" in sys.argv:
    filename = "G0-codex-bm-process-wire.json"
if "--no-banner" in sys.argv:
    filename = "G0-codex-bm-no-banner-wire.json"
if "--call-read" in sys.argv:
    filename = "G0-codex-bm-read-wire.json"
if "--mcp-only" in sys.argv:
    filename = "G0-codex-mcp-only-wire.json"
if "--admission" in sys.argv:
    filename = "G0-admission-wire.json"
(ROOT / "docs/evidence" / filename).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
