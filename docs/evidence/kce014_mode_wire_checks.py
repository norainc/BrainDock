"""纯合成的 mode-wire 元数据负测；不会启动服务或Codex。"""
import importlib.util
import json
from pathlib import Path
import sys
import subprocess

sys.dont_write_bytecode = True

SOURCE = Path(__file__).with_name("kce014_mode_wire.py")
SPEC = importlib.util.spec_from_file_location("kce014_mode_wire", SOURCE)
MODE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODE)


def check(value, name):
    if not value:
        raise AssertionError(name)


def test_request_metadata_counts_both_wire_locations_without_raw_text():
    tools = [{"type": "function", "name": f"synthetic_{i:03d}",
              "description": f"Public synthetic tool {i}",
              "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}
             for i in range(100)]
    tools.append({"type": "function", "name": "private_internal_tool", "description": "DO_NOT_PERSIST_SECRET_TEXT"})
    body = {
        "model": "gpt-6.1-sol",
        "instructions": "PRIVATE_PROMPT_SENTINEL",
        "tools": tools,
        "input": [
            {"type": "message", "role": "user", "content": "PRIVATE_USER_TEXT"},
            {"type": "additional_tools", "tools": [
                {"type": "function", "name": "synthetic_042", "parameters": {"type": "object", "properties": {}}},
                {"type": "function", "name": "private_nested_tool", "description": "DO_NOT_PERSIST_NESTED"},
            ]},
        ],
    }
    metadata = MODE.request_metadata(body)
    rendered = json.dumps(metadata, ensure_ascii=False)
    check(metadata["top_level_tools"]["count"] == 101, "top-level tools counted")
    check(metadata["top_level_tools"]["synthetic_names_count"] == 100, "top-level public synthetic names counted")
    check(len(metadata["top_level_tools"]["synthetic_names_sha256"]) == 64, "public name list digest recorded")
    check(len(metadata["additional_tools"]) == 1, "input.additional_tools item detected")
    check(metadata["additional_tools"][0]["tools"]["count"] == 2, "nested additional tools counted")
    check(metadata["additional_tools"][0]["tools"]["synthetic_names"] == ["synthetic_042"],
          "only public synthetic nested name emitted")
    check("PRIVATE_PROMPT_SENTINEL" not in rendered and "PRIVATE_USER_TEXT" not in rendered,
          "prompt/body text not stored")
    check("DO_NOT_PERSIST_SECRET_TEXT" not in rendered and "DO_NOT_PERSIST_NESTED" not in rendered,
          "non-public tool names/descriptions not stored")
    check("private_internal_tool" not in rendered and "private_nested_tool" not in rendered,
          "non-public tool names omitted")
    alias = "mcp__kce014__synthetic_042"
    check(MODE._find_direct_tool_name([{"type": "function", "name": alias}]) == alias,
          "namespaced direct synthetic function can be selected without exposing its alias")


def test_missing_requests_never_pass():
    result = MODE.assess_case(exit_code=0, requests=[], trace=[])
    check(result["status"] == "not_observed", "zero captured requests marked not observed")
    check(result["accepted"] is False, "zero requests never pass")
    trace = [{"method": "tools/list", "count": 100}, {"method": "tools/call", "synthetic_name": "synthetic_042"}]
    observed = MODE.assess_case(exit_code=0, requests=[{"top_level_tools": MODE.summarize_tools([])}], trace=trace)
    check(observed["accepted"] is False, "wire probe never represents model/token acceptance")


def test_catalog_pair_only_differs_in_two_mode_fields():
    common = {"slug": "gpt-6.1-sol", "context_window": 1000, "base_instructions": "synthetic instructions"}
    full = {"models": [dict(common, tool_mode="direct", supports_search_tool=False)]}
    lazy = {"models": [dict(common, tool_mode="code_mode_only", supports_search_tool=True)]}
    manifest = {"mode_catalog_sha256": {"full": MODE.sha256_bytes(MODE.json_bytes(full)),
                                         "lazy": MODE.sha256_bytes(MODE.json_bytes(lazy))},
                "harness_version": "codex-cli 0.174.0-alpha.17",
                "cli_sha256": MODE.PINNED_CLI_SHA256,
                "code_mode_host_sha256": MODE.PINNED_CODE_HOST_SHA256,
                "changes": {"full": {"tool_mode": "direct", "supports_search_tool": False},
                            "lazy": {"tool_mode": "code_mode_only", "supports_search_tool": True}},
                "checks": {"full_all_other_catalog_fields_identical": True,
                           "lazy_all_other_catalog_fields_identical": True}}
    check(MODE.validate_catalog_documents(full, lazy, manifest), "expected two-field mode pair validates")
    changed = {"models": [dict(common, context_window=999, tool_mode="code_mode_only", supports_search_tool=True)]}
    bad_manifest = dict(manifest, mode_catalog_sha256={"full": manifest["mode_catalog_sha256"]["full"],
                                                       "lazy": MODE.sha256_bytes(MODE.json_bytes(changed))})
    check(not MODE.validate_catalog_documents(full, changed, bad_manifest), "other catalog field drift rejected")


class FakePipe:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class TwoTimeoutProcess:
    pid = 321
    returncode = None

    def __init__(self):
        self.communicate_timeouts = []
        self.wait_timeouts = []
        self.killed = False
        self.stdout = FakePipe()
        self.stderr = FakePipe()

    def communicate(self, timeout):
        self.communicate_timeouts.append(timeout)
        raise subprocess.TimeoutExpired("fake-codex", timeout, output=b"partial", stderr=b"partial-error")

    def kill(self):
        self.killed = True

    def wait(self, timeout):
        self.wait_timeouts.append(timeout)
        self.returncode = -9
        return self.returncode


def test_two_timeouts_bound_root_and_do_not_close_held_pipes_or_start_next_mode():
    fake = TwoTimeoutProcess()
    calls = []

    def factory(*_args, **_kwargs):
        return fake

    first = MODE.run_native_process(["codex"], Path("."), {}, timeout_seconds=120, popen_factory=factory)
    check(first["timed_out"] and first["root_reaped"] is True, "timeout kills and reaps only the root PID")
    check(first["native_pid"] == 321 and fake.killed, "native PID recorded and root kill requested")
    check(fake.communicate_timeouts == [120, 10], "pipe communication attempts are bounded")
    check(fake.wait_timeouts == [10], "root wait uses fixed ten-second bound")
    check(not fake.stdout.closed and not fake.stderr.closed and first["pipe_handles_retained"],
          "held pipes are not synchronously closed after the second timeout")
    check(first["continue_allowed"] is False, "timed-out native case blocks automatic continuation")

    launched = []
    records = MODE.run_modes(("full", "lazy"), lambda mode: launched.append(mode) or first)
    check(launched == ["full"] and len(records) == 1, "lazy case is not launched after root timeout")


def main():
    import tomllib
    sample = {"command": "synthetic-python", "args": ["-I", "D:\\synthetic path\\trace.py"],
              "required": True, "startup_timeout_sec": 30}
    encoded = MODE._toml_inline(sample)
    request = {'input': [{'type': 'additional_tools', 'tools': [
        {'type': 'namespace', 'name': 'mcp__kce014', 'tools': [
            {'type': 'function', 'name': 'synthetic_042', 'parameters': {'type': 'object'}}]}]}]}
    check(MODE._find_direct_tool_name(request.get('tools')) is None,
          'legacy top-level-only direct lookup red reproduced')
    check(MODE._direct_call_from_request(request) == {'name': 'synthetic_042', 'namespace': 'mcp__kce014'},
          'actual additional_tools namespace must survive the fixed synthetic callback')
    check(MODE._direct_call_from_request({'tools': [{'type': 'function', 'name': 'mcp__kce014__synthetic_042'}]})
          == {'name': 'mcp__kce014__synthetic_042'}, 'legacy flat alias remains supported')
    ambiguous = {'tools': [{'type': 'namespace', 'name': name, 'tools': [
        {'type': 'function', 'name': 'synthetic_042'}]} for name in ('one', 'two')]}
    check(MODE._direct_call_from_request(ambiguous) is None, 'ambiguous fixed callback must be refused')
    controlled = MODE._safe_env(Path('D:/synthetic-cli'), Path('D:/synthetic-private-home'))
    check(controlled['GIT_ALLOW_PROTOCOL'] == 'file' and controlled['GIT_CONFIG_GLOBAL'] == __import__('os').devnull,
          'native startup Git cannot use external protocols or global credentials')
    check(controlled['HTTP_PROXY'] == controlled['HTTPS_PROXY'] == controlled['ALL_PROXY'] == 'http://127.0.0.1:9'
          and controlled['NO_PROXY'] == '127.0.0.1,localhost', 'only loopback bypasses denied HTTP proxy')
    check(tomllib.loads('server=' + encoded)['server'] == sample,
          'fixed MCP args list must roundtrip TOML before server bind')
    launched = []
    def broken(mode):
        launched.append(mode)
        raise ValueError('synthetic preflight error')
    stopped = MODE.run_modes(('full', 'lazy'), broken)
    check(launched == ['full'] and stopped[0]['failure'] == 'case-exception'
          and stopped[0]['continue_allowed'] is False, 'unexpected case exception stops and retains failure')
    report, directory = MODE.new_output_paths('pure-output-path-guard-test')
    check(not report.exists() and not directory.exists(), 'new outputs need not exist')
    for value in ('../escape', 'a/b', 'a\\b', ''):
        try:
            MODE.new_output_paths(value)
        except MODE.ModeWireError:
            pass
        else:
            raise AssertionError('unsafe output suffix accepted')
    test_request_metadata_counts_both_wire_locations_without_raw_text()
    test_missing_requests_never_pass()
    test_catalog_pair_only_differs_in_two_mode_fields()
    test_two_timeouts_bound_root_and_do_not_close_held_pipes_or_start_next_mode()
    print("KCE-014 mode-wire metadata checks: PASS (synthetic only; no server, CLI, network, or model)")


if __name__ == "__main__":
    main()
