"""本地确定性provider观察已安装Codex实际schema；无模型/Token通过声明。"""
from datetime import datetime, timezone
import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
from g0_run import ENV
from kce012_codex import toml
from mcp import Client, StdioServerParameters

captures = []
catalog = json.loads((ROOT / "runtime/kce014-bundled-models-20261202.json").read_bytes())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        payload = json.dumps(dict(models=[model for model in catalog["models"] if model["slug"] == "gpt-6.1-sol"])).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # 只存合成工具schema和声明模型；不保留prompt/header/认证信息。
        captures.append(dict(path=self.path, model=body.get("model"), tools=body.get("tools", []), request_keys=sorted(body)))
        message = dict(id="msg_kce014", type="message", status="completed", role="assistant",
            content=[dict(type="output_text", text="SYNTHETIC_TRANSPORT_ONLY", annotations=[])])
        response = dict(id="resp_kce014", object="response", created_at=int(time.time()), status="completed",
                        model="gpt-6.1-sol", output=[message], error=None)
        events = [dict(type="response.created", response=response | dict(status="in_progress", output=[])),
            dict(type="response.output_item.added", output_index=0, item=message | dict(status="in_progress", content=[])),
            dict(type="response.content_part.added", item_id=message["id"], output_index=0, content_index=0,
                 part=dict(type="output_text", text="", annotations=[])),
            dict(type="response.output_text.delta", item_id=message["id"], output_index=0, content_index=0, delta="SYNTHETIC_TRANSPORT_ONLY", logprobs=[]),
            dict(type="response.output_text.done", item_id=message["id"], output_index=0, content_index=0, text="SYNTHETIC_TRANSPORT_ONLY", logprobs=[]),
            dict(type="response.output_item.done", output_index=0, item=message), dict(type="response.completed", response=response)]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for index, event in enumerate(events):
            event["sequence_number"] = index
            self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode())
        self.wfile.flush()


def names(value):
    if isinstance(value, dict):
        return ([value["name"]] if isinstance(value.get("name"), str) else []) + [name for item in value.values() for name in names(item)]
    if isinstance(value, list):
        return [name for item in value for name in names(item)]
    return []


def main():
    destination = ROOT / "docs/evidence/KCE-014-native-wire-second-20261202.json"
    assert not destination.exists()
    folder = ROOT / "runtime/kce014/native-wire-second-20261202"
    folder.mkdir()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    records = []
    try:
        provider = dict(name="KCE014 local deterministic stub", base_url=f"http://127.0.0.1:{server.server_port}/v1",
            wire_api="responses", requires_openai_auth=False, supports_websockets=False, request_max_retries=0, stream_max_retries=0)
        mcp = dict(command=sys.executable, args=["-I", str(ROOT / "docs/evidence/kce014_many_tools.py")], required=True, startup_timeout_sec=30)
        for name, flags in (("installed-default", []), ("code-mode-search-enabled", ["--enable", "code_mode_tool_search"])):
            captures.clear()
            command = ["codex", "--no-daemon", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--json", "--cd", str(folder),
                "--disable", "apps", "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
                "--disable", "view_image", "--disable", "image_generation", "--disable", "goals",
                "-c", 'model_provider="kce014-local"', "-c", 'model="gpt-6.1-sol"', "-c", "model_providers.kce014-local="+toml(provider),
                "-c", "mcp_servers.kce014="+toml(mcp), "-c", 'web_search="disabled"', "-c", "analytics.enabled=false", "-c", 'otel.exporter="none"',
                *flags, "Find and call the local kce014 synthetic_042 tool, then report its synthetic marker. No shell or network tools."]
            start = time.perf_counter()
            try:
                result = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8", errors="replace", timeout=90, stdin=subprocess.DEVNULL)
                code, stdout, stderr = result.returncode, result.stdout, result.stderr
            except subprocess.TimeoutExpired:
                code, stdout, stderr = -1, "", "Bounded local transport timeout; not passed."
            records.append(dict(case=name, command=command, exit_code=code, elapsed_seconds=time.perf_counter()-start,
                requests=list(captures), stdout=stdout, stderr=stderr,
                synthetic_schema_names=sorted(set(n for c in captures for n in names(c["tools"]) if "synthetic_" in n))))
            print(json.dumps(dict(case=name, exit_code=code, requests=len(captures), synthetic_schemas=len(records[-1]["synthetic_schema_names"]))), flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    with destination.open("x", encoding="utf-8") as file:
        json.dump(dict(verified_at=datetime.now(timezone.utc).isoformat(), records=records,
            scope="已安装CLI+本地确定性provider/schema探测；无真实模型、发现/执行成功或Token节省证据，不认证native_lazy/A12"), file, ensure_ascii=False, indent=2)


async def sanity():
    destination = ROOT / "docs/evidence/KCE-014-many-tools-sanity-20261202.json"
    assert not destination.exists()
    source = ROOT / "docs/evidence/kce014_many_tools.py"
    async with Client(StdioServerParameters(command=sys.executable, args=["-I", str(source)], env=ENV), mode="legacy") as client:
        tools = await client.list_tools()
        result = await client.call_tool("synthetic_042", {})
    report = dict(count=len(tools.tools), source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        actual_result=result.model_dump(mode="json"), scope="真实SDK/stdio的100工具与纯只读调用；不是模型原生发现或Token测量")
    with destination.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    assert len(tools.tools) == 100 and not result.is_error
    print(json.dumps(dict(count=len(tools.tools), marker=result.structured_content)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--sanity"]:
        asyncio.run(sanity())
    else:
        main()
