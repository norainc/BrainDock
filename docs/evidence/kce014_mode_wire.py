"""本机Codex双mode请求形状观察driver；仅127.0.0.1固定合成stub，无模型/Token结论。"""
from collections import Counter
from datetime import datetime, timezone
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
from kce014_full_authority_import import checked as checked_input


ROOT = Path(__file__).resolve().parents[2]
PIN_DIR = ROOT / "runtime" / "kce014" / "harness-pinned-0174-full-20261206"
PIN_RECEIPT = PIN_DIR / "pin-receipt.json"
PINNED_CLI_SHA256 = "c1ef067ded4f73a84d01bef762949b2003e0d69a12d08397b362b343c199d20a"
PINNED_CODE_HOST_SHA256 = "a7f65980038dacc55ff9eaaf3f0099a0fccad63561f011e22ef9a8635bb28dab"
PIN_RECEIPT_SHA256 = "7e639230281d6ecea903f96bce7b0667b3062b4fe6c94f3ed40cc339b906ae8b"
# Set only after the main agent prepares and independently verifies the 0.174 manifest.
MODE_MANIFEST_SHA256 = "ee64426e88b9f0f040e30c9fcf4fddb9da4268e19601eba8f375cd66186b5a73"
FULL_CATALOG_SHA256 = "552c0dfaf9b77be8d1b3358be2f8e4c1deb89a6757da1f283e2e7d9e99e7ca79"
LAZY_CATALOG_SHA256 = "2689048c206375d5baf2c4408929644c2dabbc6537caa77f1d750f8cd8844389"
EXPECTED_MODEL = "gpt-6.1-sol"
EXPECTED_VERSION_PREFIX = "codex-cli 0.174."
SYNTHETIC_NAME = re.compile(r"(synthetic_\d{3})(?!\d)")
SAFE_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,120}\Z")
SAFE_SHAPE_KEYS = {"type", "name", "tools", "parameters", "properties", "additionalProperties", "required",
                   "defer_loading", "description", "strict", "namespace", "input_schema", "schema", "function",
                   "instructions", "role", "content", "text", "annotations", "tool_choice"}
SAFE_REQUEST_KEYS = {"model", "input", "instructions", "client_metadata", "tool_choice", "tools",
                     "max_output_tokens", "stream", "temperature", "parallel_tool_calls", "metadata", "service_tier"}
SAFE_EVENT_TYPES = {"thread.started", "turn.started", "item.completed", "turn.completed", "error",
                    "response.created", "response.output_item.added", "response.output_item.done",
                    "response.function_call_arguments.delta", "response.function_call_arguments.done",
                    "response.custom_tool_call_input.delta", "response.custom_tool_call_input.done",
                    "response.completed", "response.content_part.added", "response.output_text.delta",
                    "response.output_text.done"}
MAX_BODY_BYTES = 2_000_000
_PENDING_PIPE_PROCESSES = []


class ModeWireError(ValueError):
    pass


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _safe_path(value, *, file=False):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ModeWireError("absolute lexical path required")
    try:
        result = checked_input(path)
    except (AssertionError, OSError, RuntimeError, ValueError):
        raise ModeWireError("unsafe path") from None
    if file and (not result.is_file() or result.is_symlink()):
        raise ModeWireError("expected regular non-symlink file")
    return result


def _inside(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def _name_matches(value, name):
    if not isinstance(value, str):
        return False
    found = {match.group(1) for match in SYNTHETIC_NAME.finditer(value)}
    return name in found


def public_synthetic_names(value):
    """只返回允许的synthetic_000..099名称，不返回任何其它工具名。"""
    names = set()
    def visit(item):
        if isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str):
                names.update(match.group(1) for match in SYNTHETIC_NAME.finditer(name)
                             if 0 <= int(match.group(1)[-3:]) < 100)
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(value)
    return sorted(names)


def _shape(value, depth=0):
    if depth > 12:
        return {"type": "depth-limited"}
    if isinstance(value, dict):
        keys = sorted(key for key in value if isinstance(key, str) and key in SAFE_SHAPE_KEYS)
        other_count = sum(1 for key in value if key not in SAFE_SHAPE_KEYS)
        children = {}
        for key in keys:
            child = value[key]
            if key == "properties" and isinstance(child, dict):
                shapes = sorted({json.dumps(_shape(item, depth + 1), sort_keys=True, separators=(",", ":"))
                                 for item in child.values()})
                children[key] = {"type": "object", "property_count": len(child), "value_shapes": shapes}
            else:
                children[key] = _shape(child, depth + 1)
        return {"type": "object", "keys": keys, "other_key_count": other_count, "children": children}
    if isinstance(value, list):
        item_shapes = {json.dumps(_shape(item, depth + 1), sort_keys=True, separators=(",", ":")) for item in value[:256]}
        return {"type": "array", "length": len(value), "item_shape_count": len(item_shapes)}
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, (int, float)):
        return {"type": "number"}
    return {"type": "string"}


def summarize_tools(value):
    """输出工具schema的公开名称、计数、shape、UTF-8长度与SHA；不保留描述。"""
    names = public_synthetic_names(value)
    try:
        encoded = json_bytes(value)
    except (TypeError, ValueError):
        encoded = b""
    if isinstance(value, list):
        count = len(value)
    elif value is None:
        count = 0
    else:
        count = 1
    return {"kind": type(value).__name__, "count": count, "utf8_bytes": len(encoded),
            "sha256": sha256_bytes(encoded), "shape": _shape(value),
            "synthetic_names": names, "synthetic_names_count": len(names),
            "synthetic_names_sha256": sha256_bytes(json_bytes(names))}


def request_metadata(body):
    """从POST body提取tools和input.additional_tools摘要，不返回原始body/text。"""
    if not isinstance(body, dict):
        raise ModeWireError("request JSON must be object")
    input_items = body.get("input")
    if not isinstance(input_items, list):
        input_items = []
    additional = []
    item_types = Counter()
    for index, item in enumerate(input_items):
        if isinstance(item, dict):
            item_type = item.get("type") if item.get("type") in {"additional_tools", "message", "function_call", "function_call_output"} else "other"
            item_types[item_type] += 1
            if item_type == "additional_tools":
                value = item.get("tools")
                additional.append({"input_index": index, "tools": summarize_tools(value)})
    model = body.get("model")
    return {"model": model if model == EXPECTED_MODEL else "other-or-missing",
            "top_level_tools": summarize_tools(body.get("tools")),
            "additional_tools": additional,
            "request_keys": sorted(key for key in body if isinstance(key, str) and key in SAFE_REQUEST_KEYS),
            "input_item_count": len(input_items), "input_item_type_counts": dict(sorted(item_types.items()))}


def _find_direct_tool_name(value):
    names = set()
    def visit(item):
        if isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str) and _name_matches(name, "synthetic_042") and SAFE_TOOL_NAME.fullmatch(name):
                names.add(name)
            for child in item.values():
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)
    visit(value)
    return next(iter(names)) if len(names) == 1 else None


def validate_catalog_documents(full, lazy, manifest, *, full_sha=None, lazy_sha=None):
    if not isinstance(full, dict) or not isinstance(lazy, dict) or set(full) != set(lazy):
        return False
    full_models, lazy_models = full.get("models"), lazy.get("models")
    if not isinstance(full_models, list) or not isinstance(lazy_models, list) or len(full_models) != len(lazy_models):
        return False
    if not isinstance(manifest, dict) or manifest.get("checks") != {
            "full_all_other_catalog_fields_identical": True,
            "lazy_all_other_catalog_fields_identical": True}:
        return False
    if not str(manifest.get("harness_version", "")).startswith(EXPECTED_VERSION_PREFIX):
        return False
    if manifest.get("cli_sha256") != PINNED_CLI_SHA256 or manifest.get("code_mode_host_sha256") != PINNED_CODE_HOST_SHA256:
        return False
    if manifest.get("changes") != {
            "full": {"tool_mode": "direct", "supports_search_tool": False},
            "lazy": {"tool_mode": "code_mode_only", "supports_search_tool": True}}:
        return False
    full_by_slug = {row.get("slug"): row for row in full_models if isinstance(row, dict)}
    lazy_by_slug = {row.get("slug"): row for row in lazy_models if isinstance(row, dict)}
    if len(full_by_slug) != len(full_models) or set(full_by_slug) != set(lazy_by_slug):
        return False
    target = full_by_slug.get(EXPECTED_MODEL)
    lazy_target = lazy_by_slug.get(EXPECTED_MODEL)
    if not isinstance(target, dict) or not isinstance(lazy_target, dict):
        return False
    for slug in full_by_slug:
        a, b = full_by_slug[slug], lazy_by_slug[slug]
        if slug == EXPECTED_MODEL:
            a_copy, b_copy = dict(a), dict(b)
            a_copy.pop("tool_mode", None)
            a_copy.pop("supports_search_tool", None)
            b_copy.pop("tool_mode", None)
            b_copy.pop("supports_search_tool", None)
            if a_copy != b_copy:
                return False
        elif a != b:
            return False
    if target.get("tool_mode") != "direct" or target.get("supports_search_tool") is not False:
        return False
    if lazy_target.get("tool_mode") != "code_mode_only" or lazy_target.get("supports_search_tool") is not True:
        return False
    hashes = manifest.get("mode_catalog_sha256", {})
    full_sha = full_sha or sha256_bytes(json_bytes(full))
    lazy_sha = lazy_sha or sha256_bytes(json_bytes(lazy))
    return hashes.get("full") == full_sha and hashes.get("lazy") == lazy_sha


def assess_case(*, exit_code, requests, trace):
    has_request = isinstance(requests, list) and len(requests) > 0
    list_ok = any(isinstance(row, dict) and row.get("method") == "tools/list" and row.get("count") == 100 for row in trace or [])
    call_ok = any(isinstance(row, dict) and row.get("method") == "tools/call" and row.get("synthetic_name") == "synthetic_042" for row in trace or [])
    return {"status": "observed" if has_request else "not_observed",
            "accepted": False,
            "request_captured": has_request,
            "cli_exit_zero": type(exit_code) is int and exit_code == 0,
            "mcp_list_100": list_ok,
            "mcp_call_synthetic_042": call_ok,
            "trace_complete": list_ok and call_ok,
            "scope": "wire shape and deterministic synthetic MCP trace only; model quality, Token, A12, savings remain Not tested"}


def _safe_trace(path):
    rows = []
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            rows.append({"method": "invalid-record"})
            continue
        if value.get("stage") == "process-started":
            rows.append({"method": "process-started"})
        elif value.get("method") == "tools/list":
            rows.append({"method": "tools/list", "count": value.get("count") if type(value.get("count")) is int else None})
        elif value.get("method") == "tools/call":
            name = value.get("synthetic_name")
            rows.append({"method": "tools/call", "synthetic_name": name if isinstance(name, str) and re.fullmatch(r"synthetic_\d{3}", name) and int(name[-3:]) < 100 else "OTHER"})
        else:
            rows.append({"method": "unknown"})
    return rows


def _events_summary(stdout):
    types = Counter()
    complete = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        event_type = event.get("type")
        if isinstance(event_type, str):
            safe_type = event_type if event_type in SAFE_EVENT_TYPES else "other"
            types[safe_type] += 1
            complete = complete or safe_type == "turn.completed"
    return {"event_type_counts": dict(sorted(types.items())), "native_complete": complete}


def _toml_string(value):
    return json.dumps(value, ensure_ascii=False)


def _toml_inline(value):
    parts = []
    for key, item in value.items():
        if isinstance(item, bool):
            encoded = "true" if item else "false"
        elif isinstance(item, int):
            encoded = str(item)
        elif isinstance(item, str):
            encoded = _toml_string(item)
        elif isinstance(item, list) and all(isinstance(value, str) for value in item):
            encoded = json.dumps(item, ensure_ascii=False)
        else:
            raise ModeWireError("unsupported local TOML value")
        parts.append(f"{key} = {encoded}")
    return "{ " + ", ".join(parts) + " }"


def _safe_env(cli_dir, codex_home):
    env = {}
    for key in ("SystemRoot", "WINDIR", "TEMP", "TMP", "PATHEXT", "COMSPEC"):
        value = os.environ.get(key)
        if value:
            env[key] = value
    existing_path = os.environ.get("PATH", "")
    env["PATH"] = str(cli_dir) + (os.pathsep + existing_path if existing_path else "")
    env["CODEX_HOME"] = str(codex_home)
    env.update(HOME=str(codex_home), USERPROFILE=str(codex_home),
               APPDATA=str(codex_home / 'appdata'), LOCALAPPDATA=str(codex_home / 'localappdata'),
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file',
               GIT_TERMINAL_PROMPT='0', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               ALL_PROXY='http://127.0.0.1:9', NO_PROXY='127.0.0.1,localhost')
    env["PYTHONUTF8"] = "1"
    return env


def run_native_process(command, cwd, env, *, timeout_seconds=120, popen_factory=subprocess.Popen):
    """Bound only the native root process and pipe collection; process-tree cleanup is unverified."""
    process = None
    start = time.perf_counter()
    try:
        process = popen_factory(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
        native_pid = process.pid
        try:
            stdout, stderr = process.communicate(timeout=timeout_seconds)
            return {"native_pid": native_pid, "exit_code": process.returncode, "timed_out": False,
                    "root_reaped": True, "pipe_eof": True, "pipe_handles_retained": False,
                    "continue_allowed": process.returncode == 0, "stdout": stdout or b"",
                    "stderr_metadata": {"utf8_bytes": len(stderr or b""), "sha256": sha256_bytes(stderr or b"")},
                    "elapsed_seconds": time.perf_counter() - start, "failure": None}
        except subprocess.TimeoutExpired as first_timeout:
            partial_out = first_timeout.output or b""
            partial_err = first_timeout.stderr or b""
            kill_error = None
            try:
                process.kill()
            except Exception as exc:
                kill_error = type(exc).__name__
            root_reaped = False
            try:
                process.wait(timeout=10)
                root_reaped = True
            except Exception as exc:
                kill_error = kill_error or type(exc).__name__
            try:
                stdout, stderr = process.communicate(timeout=10)
                partial_out = stdout or partial_out
                partial_err = stderr or partial_err
                pipe_eof, retained = True, False
            except subprocess.TimeoutExpired as second_timeout:
                partial_out = second_timeout.output or partial_out
                partial_err = second_timeout.stderr or partial_err
                # Retain the Popen and pipe handles; closing them may block behind a descendant.
                _PENDING_PIPE_PROCESSES.append(process)
                pipe_eof, retained = False, True
            except Exception as exc:
                _PENDING_PIPE_PROCESSES.append(process)
                pipe_eof, retained = False, True
                kill_error = kill_error or type(exc).__name__
            return {"native_pid": native_pid, "exit_code": process.returncode, "timed_out": True,
                    "root_reaped": root_reaped, "pipe_eof": pipe_eof, "pipe_handles_retained": retained,
                    "continue_allowed": False, "stdout": partial_out or b"",
                    "stderr_metadata": {"utf8_bytes": len(partial_err or b""),
                                        "sha256": sha256_bytes(partial_err or b"")},
                    "elapsed_seconds": time.perf_counter() - start,
                    "failure": "timeout" if kill_error is None else "timeout-or-root-lifecycle-error",
                    "lifecycle_error_type": kill_error}
    except Exception as exc:
        root_reaped = False
        stdout = stderr = b""
        lifecycle_error = type(exc).__name__
        retained = process is not None
        if process is not None:
            try:
                process.kill()
            except Exception as kill_exc:
                lifecycle_error = type(kill_exc).__name__
            try:
                process.wait(timeout=10)
                root_reaped = True
            except Exception as wait_exc:
                lifecycle_error = type(wait_exc).__name__
            try:
                stdout, stderr = process.communicate(timeout=10)
                retained = False
            except Exception as pipe_exc:
                lifecycle_error = type(pipe_exc).__name__
                _PENDING_PIPE_PROCESSES.append(process)
        return {"native_pid": getattr(process, "pid", None), "exit_code": getattr(process, "returncode", None),
                "timed_out": False, "root_reaped": root_reaped, "pipe_eof": not retained,
                "pipe_handles_retained": retained, "continue_allowed": False,
                "stdout": stdout or b"", "stderr_metadata": {"utf8_bytes": len(stderr or b""),
                                                                  "sha256": sha256_bytes(stderr or b"")},
                "elapsed_seconds": time.perf_counter() - start, "failure": "process-lifecycle-error",
                "lifecycle_error_type": lifecycle_error}


def run_modes(modes, case_runner):
    """Run sequentially, stopping after any incomplete or failed native lifecycle."""
    records = []
    for mode in modes:
        try:
            result = case_runner(mode)
        except Exception as error:
            result = {"mode": mode, "continue_allowed": False, "exit_code": None,
                      "timed_out": None, "request_count": None, "native_pid": None,
                      "failure": "case-exception", "error_type": type(error).__name__,
                      "server_and_process_cleanup_certified": False,
                      "assessment": {"status": "incomplete", "accepted": False}}
        records.append(result)
        if result.get("continue_allowed") is not True:
            break
    return records


def validate_inputs(cli_dir, full_catalog, lazy_catalog, manifest_path):
    cli_dir = _safe_path(cli_dir)
    full_catalog = _safe_path(full_catalog, file=True)
    lazy_catalog = _safe_path(lazy_catalog, file=True)
    expected_cli = checked_input(PIN_DIR)
    if cli_dir != expected_cli:
        raise ModeWireError("CLI directory must be the pinned local 0.174 runtime")
    kce014_runtime = checked_input(ROOT / "runtime" / "kce014")
    if not _inside(full_catalog, kce014_runtime) or not _inside(lazy_catalog, kce014_runtime):
        raise ModeWireError("catalogs must be under runtime/kce014")
    cli = _safe_path(cli_dir / "codex.exe", file=True)
    code_host = _safe_path(cli_dir / "codex-code-mode-host.exe", file=True)
    if sha256_file(cli) != PINNED_CLI_SHA256 or sha256_file(code_host) != PINNED_CODE_HOST_SHA256:
        raise ModeWireError("pinned Codex executable or CodeModeHost SHA drift")
    pin = _safe_path(PIN_RECEIPT, file=True)
    if sha256_file(pin) != PIN_RECEIPT_SHA256:
        raise ModeWireError("pinned runtime receipt SHA drift")
    pin_data = _read_json(pin)
    expected_files = {"codex.exe": PINNED_CLI_SHA256, "codex-code-mode-host.exe": PINNED_CODE_HOST_SHA256}
    if pin_data.get("files_sha256") != expected_files or Path(pin_data.get("pinned_directory", "")).resolve() != cli_dir:
        raise ModeWireError("pinned runtime receipt contents mismatch")
    manifest_path = _safe_path(manifest_path, file=True)
    if not _inside(manifest_path, kce014_runtime):
        raise ModeWireError("catalog manifest must be under runtime/kce014")
    if full_catalog.parent != manifest_path.parent or lazy_catalog.parent != manifest_path.parent:
        raise ModeWireError("full/lazy catalogs must share the manifest directory")
    if MODE_MANIFEST_SHA256 is None:
        raise ModeWireError("trusted 0.174 catalog manifest SHA has not been pinned by the main agent")
    if sha256_file(manifest_path) != MODE_MANIFEST_SHA256:
        raise ModeWireError("native mode catalog manifest SHA drift")
    manifest = _read_json(manifest_path)
    if (manifest.get("model") != EXPECTED_MODEL
            or manifest.get("cli_sha256") != PINNED_CLI_SHA256
            or manifest.get("code_mode_host_sha256") != PINNED_CODE_HOST_SHA256):
        raise ModeWireError("native catalog manifest identity invalid")
    full_bytes, lazy_bytes = full_catalog.read_bytes(), lazy_catalog.read_bytes()
    if sha256_bytes(full_bytes) != FULL_CATALOG_SHA256 or sha256_bytes(lazy_bytes) != LAZY_CATALOG_SHA256:
        raise ModeWireError("catalog files differ from main-agent trusted hashes")
    full, lazy = json.loads(full_bytes), json.loads(lazy_bytes)
    if not validate_catalog_documents(full, lazy, manifest,
            full_sha=sha256_bytes(full_bytes), lazy_sha=sha256_bytes(lazy_bytes)):
        raise ModeWireError("catalog manifest or mode-only delta mismatch")
    return {"cli_dir": cli_dir, "cli": cli, "code_host": code_host,
            "full_catalog": full_catalog, "lazy_catalog": lazy_catalog,
            "manifest": manifest, "manifest_sha256": MODE_MANIFEST_SHA256,
            "catalog_sha256": {"full": sha256_bytes(full_bytes), "lazy": sha256_bytes(lazy_bytes)}}


def _provider(port):
    return {"name": "KCE014 loopback synthetic stub", "base_url": f"http://127.0.0.1:{port}/v1",
            "wire_api": "responses", "requires_openai_auth": False, "supports_websockets": False,
            "request_max_retries": 0, "stream_max_retries": 0}


def _mcp_config(trace_path):
    trace_script = ROOT / "docs" / "evidence" / "kce014_tools_trace.py"
    return {"command": sys.executable, "args": ["-I", str(trace_script), str(trace_path)],
            "required": True, "startup_timeout_sec": 30}


def _tool_response(mode, body):
    if mode == "lazy":
        code = 'const t=ALL_TOOLS.find(x=>x.name.endsWith("synthetic_042")); if(!t) throw Error("SYNTHETIC_TOOL_MISSING"); text(await tools[t.name]({}));'
        return [{"type": "custom_tool_call", "id": "ctc_kce014", "call_id": "call_kce014",
                 "name": "exec", "namespace": "functions", "input": code}], code
    direct = _direct_call_from_request(body)
    if direct is None:
        return [], None
    return [{"type": "function_call", "id": "fc_kce014", "call_id": "call_kce014",
             **direct, "arguments": "{}"}], None


def _direct_call_from_request(body):
    candidates = set()
    def visit(item, namespace=None):
        if isinstance(item, dict):
            if item.get('type') == 'namespace' and isinstance(item.get('name'), str):
                namespace = item['name']
            name = item.get('name')
            if name in ('synthetic_042', 'mcp__kce014__synthetic_042'):
                candidates.add((namespace, name))
            for value in item.values():
                visit(value, namespace)
        elif isinstance(item, list):
            for value in item:
                visit(value, namespace)
    visit(body.get('tools'))
    for item in body.get('input', []):
        if isinstance(item, dict) and item.get('type') == 'additional_tools':
            visit(item.get('tools'))
    if len(candidates) != 1:
        return None
    namespace, name = candidates.pop()
    if namespace is not None and not SAFE_TOOL_NAME.fullmatch(namespace):
        return None
    return dict(name=name, **({'namespace': namespace} if namespace else {}))


def _text_item():
    return {"id": "msg_kce014", "type": "message", "status": "completed", "role": "assistant",
            "content": [{"type": "output_text", "text": "SYNTHETIC_TRANSPORT_ONLY", "annotations": []}]}


def _stream_events(mode, body, first_request):
    output, custom_code = _tool_response(mode, body) if first_request else ([], None)
    if not output:
        output = [_text_item()]
    response = {"id": "resp_kce014", "object": "response", "created_at": int(time.time()),
                "status": "completed", "model": EXPECTED_MODEL, "output": output, "error": None}
    events = [{"type": "response.created", "response": dict(response, status="in_progress", output=[])}]
    for index, item in enumerate(output):
        events.append({"type": "response.output_item.added", "output_index": index,
                       "item": dict(item, status="in_progress") if item["type"] == "message" else dict(item, input="") if item["type"] == "custom_tool_call" else item})
        if item["type"] == "function_call":
            events.extend([
                {"type": "response.function_call_arguments.delta", "output_index": index,
                 "item_id": item["id"], "delta": item["arguments"]},
                {"type": "response.function_call_arguments.done", "output_index": index,
                 "item_id": item["id"], "arguments": item["arguments"]},
            ])
        elif item["type"] == "custom_tool_call":
            events.extend([
                {"type": "response.custom_tool_call_input.delta", "output_index": index,
                 "item_id": item["id"], "delta": custom_code},
                {"type": "response.custom_tool_call_input.done", "output_index": index,
                 "item_id": item["id"], "input": custom_code},
            ])
        events.append({"type": "response.output_item.done", "output_index": index, "item": item})
    events.append({"type": "response.completed", "response": response})
    return events


def _run_case(mode, catalog_path, inputs, output_dir, version, env):
    capture = []
    case_dir = output_dir / mode
    case_dir.mkdir(exist_ok=False)
    codex_home = case_dir / "codex-home"
    codex_home.mkdir()
    trace_path = case_dir / "mcp-startup.jsonl"
    if trace_path.exists():
        raise ModeWireError("trace output already exists")
    catalog = _read_json(catalog_path)
    allowed_model = next((row for row in catalog["models"] if row.get("slug") == EXPECTED_MODEL), None)
    if not isinstance(allowed_model, dict):
        raise ModeWireError("catalog model entry missing")
    # Fixed MCP argv must serialize successfully before opening a local listener.
    mcp = _toml_inline(_mcp_config(trace_path))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _send_json(self, value):
            raw = json_bytes(value)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.client_address[0] != "127.0.0.1" or self.path.split("?", 1)[0] != "/v1/models":
                self.send_error(404)
                return
            if "Authorization" in self.headers or "api-key" in self.headers or "x-api-key" in self.headers:
                self.send_error(401)
                return
            self._send_json({"object": "list", "data": [allowed_model]})

        def do_POST(self):
            if self.client_address[0] != "127.0.0.1" or self.path.split("?", 1)[0] != "/v1/responses":
                self.send_error(404)
                return
            if "Authorization" in self.headers or "api-key" in self.headers or "x-api-key" in self.headers:
                self.send_error(401)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(400)
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self.send_error(413)
                return
            try:
                body = json.loads(self.rfile.read(length))
                metadata = request_metadata(body)
            except (ValueError, UnicodeDecodeError, ModeWireError):
                self.send_error(400)
                return
            capture.append(metadata)
            events = _stream_events(mode, body, len(capture) == 1)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for sequence, event in enumerate(events):
                event["sequence_number"] = sequence
                self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    provider = _toml_inline(_provider(server.server_port))
    consumer_prompt = "Call the local synthetic_042 tool once with an empty object and return its fixed synthetic marker. No other tools."
    cmd = [str(inputs["cli"]), "--no-daemon", "exec", "--ignore-user-config", "--ephemeral",
           "--skip-git-repo-check", "--sandbox", "read-only", "--json", "--cd", str(case_dir),
           "--disable", "apps", "--disable", "shell_tool", "--disable", "multi_agent",
           "--disable", "multi_agent_v2", "--disable", "view_image", "--disable", "image_generation",
           "--disable", "goals", "--disable", "plugins", "--disable", "recommended_plugins",
           "--disable", "remote_plugin", "-c", 'model_provider="kce014-local"', "-c", f"model={_toml_string(EXPECTED_MODEL)}",
           "-c", f"model_catalog_json={_toml_string(str(catalog_path))}", "-c", f"model_providers.kce014-local={provider}",
           "-c", f"mcp_servers.kce014={mcp}", "-c", 'web_search="disabled"', "-c", "analytics.enabled=false",
           "-c", 'otel.exporter="none"', consumer_prompt]
    start = time.perf_counter()
    process = run_native_process(cmd, case_dir, env, timeout_seconds=120)
    stdout = process["stdout"]
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", errors="replace")
    exit_code = process["exit_code"]
    timed_out = process["timed_out"]
    try:
        pass
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=3)
    trace = _safe_trace(trace_path)
    assessment = assess_case(exit_code=exit_code, requests=capture, trace=trace)
    output_shape = _events_summary(stdout)
    return {"mode": mode, "catalog_sha256": inputs["catalog_sha256"][mode],
            "exit_code": exit_code, "timed_out": timed_out,
            "native_pid": process["native_pid"], "root_reaped": process["root_reaped"],
            "pipe_eof": process["pipe_eof"], "pipe_handles_retained": process["pipe_handles_retained"],
            "continue_allowed": process["continue_allowed"], "lifecycle_failure": process["failure"],
            "lifecycle_error_type": process.get("lifecycle_error_type"),
            "process_tree_cleanup": "not certified; only native root PID lifecycle bounded",
            "elapsed_seconds": process["elapsed_seconds"],
            "request_count": len(capture), "requests": capture,
            "response_event_summary": output_shape, "stderr_metadata": process["stderr_metadata"],
            "mcp_trace": trace, "assessment": assessment,
            "command_shape": {"executable_sha256": PINNED_CLI_SHA256,
                "model": EXPECTED_MODEL, "catalog_config": "-c model_catalog_json=ABSOLUTE_CATALOG_PATH",
                "auth": "requires_openai_auth=false; no auth header saved",
                "sandbox": "read-only", "user_config": "ignored",
                "configured_git_protocols": "file only", "configured_nonloopback_http_proxy": "closed loopback port9; not OS firewall",
                "tool_disables": ["apps", "shell_tool", "multi_agent", "multi_agent_v2", "view_image", "image_generation", "goals", "plugins", "recommended_plugins", "remote_plugin"]},
            "scope": "configured loopback stub, plugins disabled, Git file-only and non-loopback HTTP proxy denied; no OS egress certification/model/Token/A12 acceptance"}


def new_output_paths(suffix):
    if not isinstance(suffix, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", suffix):
        raise ModeWireError("suffix must contain lowercase letters, digits, and hyphens only")
    # checked_input要求目标已存在；新文件只先检查现有父目录及固定单一basename。
    report_path = checked_input(ROOT / "docs" / "evidence") / f"KCE-014-mode-wire-{suffix}.json"
    output_dir = checked_input(ROOT / "runtime" / "kce014") / f"native-mode-wire-{suffix}"
    if any(path.exists() or path.is_symlink() or path.is_junction() for path in (report_path, output_dir)):
        raise ModeWireError("output suffix already exists; prior evidence is preserved")
    return report_path, output_dir


def run(cli_dir, full_catalog, lazy_catalog, manifest_path, suffix, modes=("full", "lazy")):
    if modes not in (("full", "lazy"), ("full",), ("lazy",)):
        raise ModeWireError('only full/lazy or one explicit target mode is supported')
    inputs = validate_inputs(cli_dir, full_catalog, lazy_catalog, manifest_path)
    report_path, output_dir = new_output_paths(suffix)
    output_dir.mkdir()
    checked_input(output_dir)
    version_home = output_dir / "version-codex-home"
    version_home.mkdir()
    env_probe = _safe_env(inputs["cli_dir"], version_home)
    version_result = subprocess.run([str(inputs["cli"]), "--version"], cwd=inputs["cli_dir"], env=env_probe,
                                    capture_output=True, encoding="utf-8", errors="replace", timeout=20, shell=False)
    version = version_result.stdout.strip()
    if version_result.returncode != 0 or not version.startswith(EXPECTED_VERSION_PREFIX):
        raise ModeWireError("pinned executable did not report expected Codex 0.174 version")

    records = []
    try:
        catalogs = {"full": inputs["full_catalog"], "lazy": inputs["lazy_catalog"]}
        records = run_modes(modes, lambda mode: _run_case(
            mode, catalogs[mode], inputs, output_dir, version,
            _safe_env(inputs["cli_dir"], output_dir / mode / "codex-home")))
        stopped_modes = [mode for mode in modes if mode not in {row["mode"] for row in records}]
        report = {"verified_at": datetime.now(timezone.utc).isoformat(),
                  "harness_version": version,
                  "cli_sha256": PINNED_CLI_SHA256,
                  "code_mode_host_sha256": PINNED_CODE_HOST_SHA256,
                  "pin_receipt_sha256": PIN_RECEIPT_SHA256,
                  "catalog_manifest_sha256": inputs["manifest_sha256"],
                  "catalog_sha256": inputs["catalog_sha256"],
                  "model": EXPECTED_MODEL,
                  "records": records,
                  "requested_modes": list(modes),
                  "stopped_before_modes": stopped_modes,
                  "scope": "请求形状与loopback确定性MCP追踪；不包含模型生成、Token/费用或lazy收益/A12验收",
                  "claims": {"model_execution": False, "token_measurement": False, "A12": "Not tested"}}
        with report_path.open("xb") as stream:
            stream.write(json_bytes(report))
        return {"report": str(report_path), "output": str(output_dir), "requests": [row["request_count"] for row in records]}
    except Exception:
        # Evidence is intentionally retained if a runtime case fails.
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli-dir", required=True)
    parser.add_argument("--full-catalog", required=True)
    parser.add_argument("--lazy-catalog", required=True)
    parser.add_argument("--catalog-manifest", required=True)
    parser.add_argument("--suffix", required=True)
    parser.add_argument('--only-mode', choices=('full', 'lazy'))
    args = parser.parse_args(argv)
    modes = (args.only_mode,) if args.only_mode else ('full', 'lazy')
    print(json.dumps(run(args.cli_dir, args.full_catalog, args.lazy_catalog, args.catalog_manifest, args.suffix, modes=modes), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
