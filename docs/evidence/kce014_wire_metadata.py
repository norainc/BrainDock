"""只留本地合成provider请求元数据；无原始prompt/header/凭据/真实usage。"""
from collections import Counter
from datetime import datetime, timezone
import hashlib
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
import kce014_native_wire as wire
from g0_run import ENV
from kce012_codex import toml


def summary(value):
    strings = []
    def visit(item):
        if isinstance(item, str):
            strings.append(item)
        elif isinstance(item, dict):
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(value)
    text = "\n".join(strings)
    ids = sorted(set(re.findall(r"synthetic_(?:0[0-9][0-9])\b", text)))
    result = dict(kind=type(value).__name__, string_count=len(strings), utf8_bytes=len(text.encode("utf-8")),
        sha256=hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest(), synthetic_names=ids,
        keywords={key: text.casefold().count(key) for key in ("mcp", "tool_search", "code_mode", "namespace", "deferred")})
    if isinstance(value, list):
        result["item_count"] = len(value)
    if isinstance(value, str) and value in {"auto", "none", "required"}:
        result["public_enum"] = value
    return result


def declarations(value):
    """只摘公开工具名称/形状，不保存描述、prompt、参数值或header。"""
    if not isinstance(value, list):
        return []
    result = []
    for item in value[:128]:
        if not isinstance(item, dict):
            continue
        row = {key: item[key] for key in ("type", "name") if isinstance(item.get(key), str)
               and re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", item[key])}
        if type(item.get("defer_loading")) is bool:
            row["defer_loading"] = item["defer_loading"]
        if isinstance(item.get("tools"), list):
            row["tools"] = declarations(item["tools"])
        parameters = item.get("parameters")
        if isinstance(parameters, dict) and isinstance(parameters.get("properties"), dict):
            row["parameter_names"] = sorted(parameters["properties"])
        result.append(row)
    return result


class Handler(wire.Handler):
    def do_POST(self):
        length = int(self.headers["Content-Length"])
        if not 0 < length <= 2_000_000:
            self.send_error(413)
            return
        original_reader = self.rfile
        raw = original_reader.read(length)
        body = json.loads(raw)
        inputs = body.get("input")
        items = inputs if isinstance(inputs, list) else []
        metadata = dict(input=summary(inputs), instructions=summary(body.get("instructions")),
            client_metadata=summary(body.get("client_metadata")),
            tool_choice=summary(body.get("tool_choice")),
            roles=dict(Counter(item.get("role") for item in items if isinstance(item, dict)
                and item.get("role") in {"developer", "system", "user", "assistant", "tool"})),
            per_item=[dict(role=item.get("role") if item.get("role") in {"developer", "system", "user", "assistant", "tool"} else "other",
                item_type=item.get("type") if item.get("type") in {"additional_tools", "message", "function_call", "function_call_output"} else "other",
                tools=summary(item.get("tools")), tool_declarations=declarations(item.get("tools")),
                content=summary(item.get("content"))) for item in items if isinstance(item, dict)])
        try:
            self.rfile = io.BytesIO(raw)
            super().do_POST()
            wire.captures[-1]["tools"] = summary(body.get("tools"))
            wire.captures[-1]["metadata"] = metadata
        finally:
            self.rfile = original_reader


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "initial"
    assert phase in ("initial", "code-enabled", "traced", "code-only", "lite-shapes", "lite-declarations", "lazy-local")
    suffix = "" if phase == "initial" else "-"+phase
    date = "20261203" if phase in {"code-only", "lite-shapes", "lite-declarations", "lazy-local"} else "20261202"
    if len(sys.argv) > 2:
        date = sys.argv[2]
        assert re.fullmatch(r'[0-9]{8}', date)
    catalog_path = ROOT / f'runtime/kce014-bundled-models-{date}.json'
    if len(sys.argv) > 2:
        assert catalog_path.is_file() and not catalog_path.is_symlink() and catalog_path.stat().st_size <= 8*1024*1024
        wire.catalog = json.loads(catalog_path.read_bytes())
    version = subprocess.check_output(['codex', '--version'], cwd=ROOT, env=ENV, text=True, encoding='utf-8').strip()
    destination = ROOT / ("docs/evidence/KCE-014-wire-metadata"+suffix+"-"+date+".json")
    assert not destination.exists()
    folder = ROOT / ("runtime/kce014/wire-metadata"+suffix+"-"+date)
    folder.mkdir()
    original_post = wire.Handler.do_POST
    if phase == "lazy-local":
        def deterministic_call(self):
            if wire.captures:
                return original_post(self)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            wire.captures.append(dict(path=self.path, model=body.get("model"), tools=body.get("tools", []), request_keys=sorted(body)))
            code = 'const t=ALL_TOOLS.find(x=>x.name.endsWith("synthetic_042")); if(!t) throw Error("SYNTHETIC_TOOL_MISSING"); text(await tools[t.name]({}));'
            item = dict(type="custom_tool_call", id="ctc_kce014", call_id="call_kce014", name="exec", namespace="functions", input=code)
            response = dict(id="resp_kce014_call", object="response", status="completed", created_at=int(time.time()), model="gpt-6.1-sol", output=[item], error=None)
            events = [dict(type="response.created", response=response | dict(status="in_progress", output=[])),
                      dict(type="response.output_item.added", output_index=0, item=item | dict(input="")),
                      dict(type="response.custom_tool_call_input.delta", output_index=0, item_id=item["id"], delta=code),
                      dict(type="response.custom_tool_call_input.done", output_index=0, item_id=item["id"], input=code),
                      dict(type="response.output_item.done", output_index=0, item=item),
                      dict(type="response.completed", response=response)]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for number, event in enumerate(events):
                event["sequence_number"] = number
                self.wfile.write(("event: "+event["type"]+"\ndata: "+json.dumps(event)+"\n\n").encode())
            self.wfile.flush()
        wire.Handler.do_POST = deterministic_call
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    records = []
    try:
        provider = dict(name="KCE014 local deterministic stub", base_url=f"http://127.0.0.1:{server.server_port}/v1",
            wire_api="responses", requires_openai_auth=False, supports_websockets=False, request_max_retries=0, stream_max_retries=0)
        mcp = dict(command=sys.executable, args=["-I", str(ROOT / "docs/evidence/kce014_many_tools.py")], required=True, startup_timeout_sec=30)
        if phase in {"traced", "lazy-local"}:
            mcp["args"] = ["-I", str(ROOT / "docs/evidence/kce014_tools_trace.py"), str(folder / "mcp-startup.jsonl")]
        cases = (("installed-default", []), ("code-mode-search-enabled", ["--enable", "code_mode_tool_search"])) if phase == "initial" else (
            ("code-mode-and-search-enabled", ["--enable", "code_mode", "--enable", "code_mode_tool_search"]),)
        if phase == "code-only":
            # 已安装模型元数据 tool_mode=code_mode_only；只补先前未开启的同名特性。
            cases = (("explicit-code-mode-only", ["--enable", "code_mode", "--enable", "code_mode_only", "--enable", "code_mode_tool_search"]),)
        for name, flags in cases:
            wire.captures.clear()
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
                requests=list(wire.captures), stdout=stdout, stderr=stderr))
            if phase in {"traced", "lazy-local"}:
                trace = folder / "mcp-startup.jsonl"
                records[-1]["mcp_trace"] = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()] if trace.exists() else []
            print(json.dumps(dict(case=name, requests=len(wire.captures), exit_code=code)), flush=True)
    finally:
        wire.Handler.do_POST = original_post
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    with destination.open("x", encoding="utf-8") as file:
        json.dump(dict(verified_at=datetime.now(timezone.utc).isoformat(), harness_version=version,
            catalog_sha256=hashlib.sha256(catalog_path.read_bytes()).hexdigest() if catalog_path.is_file() else None,
            records=records, scope="本地确定性stub，仅请求形状/长度/摘要/合成名称；无prompt/header/凭据。脚本驱动native调用trace不是真实模型选择，usage0不计A12"), file, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
