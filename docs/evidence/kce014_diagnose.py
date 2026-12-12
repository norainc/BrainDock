"""只读复用原33任务/1k笔记，公开BM搜索与readiness透明计时。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/evidence"))
sys.path.insert(0, str(ROOT / "packages"))
from g0_linux_chain import container_args
from g0_run import ENV
from mcp import Client, StdioServerParameters
from kce_core.adapters.basic_memory import BasicMemoryMCP


async def main():
    fixture = ROOT / "runtime/kce009/eval-20261201T084549"
    native = sys.argv[1:] == ["--native"]
    assert not sys.argv[1:] or native
    output = ROOT / "runtime/kce014" / (("native-" if native else "diagnose-") + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    output.mkdir(parents=True)
    files = sorted((fixture / "vault").rglob("*.md"))
    before = {p.relative_to(fixture).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    tasks_path = fixture / "KCE-009-tasks.json"
    tasks_raw = tasks_path.read_bytes()
    tasks = json.loads(tasks_raw)["tasks"]
    assert len(tasks) == 33 and len(files) == 1000
    args = container_args({"fixture": str(fixture)})
    driver = ROOT / "docs/evidence/kce014_timed_driver.py"
    args[-1:-1] = ["--mount", f"type=bind,src={driver},dst=/driver.py,readonly",
                   "--mount", f"type=bind,src={output},dst=/diagnostic",
                   "--env", "HOME=/state/home", "--env", "USERPROFILE=/state/home",
                   "--env", "APPDATA=/state/appdata", "--env", "LOCALAPPDATA=/state/localappdata"]
    launcher = ("import os,sys; from pathlib import Path; "
        "from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS; "
        "policy=Path(os.environ['BASIC_MEMORY_CONFIG_DIR'])/'.bmignore'; "
        "policy.write_bytes(('\\n'.join(sorted(DEFAULT_IGNORE_PATTERNS|{'.knowledge/','inbox/'}))+'\\n').encode('utf-8')); "
        "os.execv(sys.executable,[sys.executable,'/driver.py'])")
    rows = []
    parameters = StdioServerParameters(command="docker", args=[*args, "python", "-c", launcher], env=ENV)
    if native:
        from basic_memory.ignore_utils import DEFAULT_IGNORE_PATTERNS
        for name in before:
            destination = output / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((fixture / name).read_bytes())
        (output / "vault/inbox").mkdir()
        profile = output / "profile"
        profile.mkdir()
        (profile / ".bmignore").write_bytes(("\n".join(sorted(DEFAULT_IGNORE_PATTERNS | {".knowledge/", "inbox/"}))+"\n").encode())
        env = dict(ENV, BASIC_MEMORY_HOME=str(output / "vault"), BASIC_MEMORY_CONFIG_DIR=str(profile),
                   FASTMCP_SHOW_SERVER_BANNER="false", FASTMCP_CHECK_FOR_UPDATES="off",
                   KCE014_DIAG_LOG=str(output / "readiness.jsonl"), PYTHONDONTWRITEBYTECODE="1")
        parameters = StdioServerParameters(command=sys.executable, args=["-I", "-X", "utf8", str(driver)], env=env)
    async with Client(parameters, mode="legacy", read_timeout_seconds=600) as client:
        backend = BasicMemoryMCP(client, project="main", timeout=30)
        for round_number in range(1, 4):
            for task in tasks:
                start = time.perf_counter()
                result = await backend.search(task["query"])
                rows.append(dict(round=round_number, label=task["label"],
                                 paths=len(result["paths"]), latency_ms=(time.perf_counter()-start)*1000))
            print(json.dumps({"round": round_number, "finished": len(rows)}), flush=True)
    unchanged = all(hashlib.sha256((fixture / p).read_bytes()).hexdigest() == sha for p, sha in before.items())
    report = dict(task="KCE-014", fixture=str(fixture), native_windows=native, tasks_sha256=hashlib.sha256(tasks_raw).hexdigest(),
                  files_sha256=before, unchanged=unchanged, rows=rows,
                  scope="原样本公开BM诊断；没有产品优化、模型质量或Token通过声明")
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(output / "report.json"), "unchanged": unchanged}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
