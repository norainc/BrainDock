"""新合成Git夹具：UI编辑由Computer Use执行，此脚本不伪造UI写入。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "docs/evidence"))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.knowledge import parse_note
from g0_run import ENV
import yaml

NOTE = "KCE014 Roundtrip.md"


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(base, directory, *arguments):
    environment = ENV | dict(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    command = ["git", "-c", "user.name=KCE Synthetic Roundtrip", "-c", "user.email=kce014@example.invalid",
               "-c", "core.hooksPath="+str(base / "empty-template"), "-c", "credential.helper=",
               "-c", "protocol.allow=never", "-c", "protocol.file.allow=always", "-c", "core.autocrlf=false", *arguments]
    result = subprocess.run(command, cwd=directory, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=90)
    with (base / "git-commands.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(dict(command=command, cwd=str(directory), exit_code=result.returncode,
                                   stdout=result.stdout, stderr=result.stderr))+"\n")
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


async def main():
    stage = sys.argv[1]
    if stage == "prepare":
        base = ROOT / "runtime/kce013" / ("kce014-obsidian-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
        for name in ("vault-a", "empty-template", "appdata", "localappdata", "user-data"):
            (base / name).mkdir(parents=True)
        vault = base / "vault-a"
        raw = (ROOT / "runtime/kce009/eval-20261201T084549/vault/published/KB-KCE009-0001.md").read_text(encoding="utf-8")
        metadata, _ = parse_note(raw)
        metadata.pop("permalink", None)
        metadata.update(id="KB-KCE014-ROUNDTRIP", title="KCE014 Roundtrip", revision=1, status="draft")
        (vault / NOTE).write_text("---\n"+yaml.safe_dump(metadata)+"---\n\nKCE014_SAME_FILE_BASELINE\n", encoding="utf-8", newline="\n")
        (vault / ".gitattributes").write_text("*.md text eol=lf\n", encoding="utf-8")
        (vault / ".gitignore").write_text(".obsidian/\n.trash/\n", encoding="utf-8")
        backend = BasicMemoryCLI(vault, base / "bm-a", index_timeout_seconds=600)
        await backend.index()
        git(base, base, "init", "--bare", "--initial-branch=main", "--template="+str(base / "empty-template"), str(base / "remote.git"))
        git(base, vault, "init", "--initial-branch=main", "--template="+str(base / "empty-template"))
        git(base, vault, "add", "--", NOTE, ".gitattributes", ".gitignore")
        git(base, vault, "commit", "-m", "Synthetic same-file baseline")
        git(base, vault, "remote", "add", "origin", str(base / "remote.git"))
        git(base, vault, "push", "-u", "origin", "HEAD")
        git(base, base, "clone", "--template="+str(base / "empty-template"), str(base / "remote.git"), str(base / "vault-b"))
        save(base / "baseline.json", dict(note=NOTE, sha256=sha(vault / NOTE), git_head=git(base, vault, "rev-parse", "HEAD")))
        # 仅独立合成Electron配置；实际笔记编辑必须来自UI。
        environment = ENV | dict(APPDATA=str(base / "appdata"), LOCALAPPDATA=str(base / "localappdata"))
        executable = ROOT / "runtime/g0/obsidian/app/Obsidian.exe"
        command = [str(executable), "--user-data-dir="+str(base / "user-data"), "--proxy-server=http://127.0.0.1:9"]
        process = subprocess.Popen(command, cwd=base, env=environment, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0))
        save(base / "app-launch.json", dict(pid=process.pid, command=command, executable_sha256=sha(executable)))
        print(json.dumps(dict(fixture=str(base), vault=str(vault), expected_ui_revision=2)), flush=True)
        return
    base = Path(sys.argv[2]).absolute()
    assert base.parent == ROOT / "runtime/kce013" and base.name.startswith("kce014-obsidian-")
    vault = base / "vault-a"
    backend = BasicMemoryCLI(vault, base / "bm-a", index_timeout_seconds=600)
    if stage == "bm-write":
        metadata, body = parse_note((vault / NOTE).read_text(encoding="utf-8"))
        assert metadata["revision"] == 2 and "KCE014_OBSIDIAN_UI_WRITE" in body
        before = (vault / NOTE).read_bytes()
        (base / "ui-preimage.bin").open("xb").write(before)
        await backend.index()
        assert (await backend.read(NOTE))["content"].encode() == before == (vault / NOTE).read_bytes()
        metadata["revision"] = 3
        content = "---\n"+yaml.safe_dump(metadata)+"---\n"+body.rstrip()+"\nKCE014_BASIC_MEMORY_WRITE\n"
        async with backend.connect() as connected:
            await connected._call("bm_write", dict(identifier=NOTE, content=content, overwrite=True))
            result = await connected.read(NOTE)
        actual = (vault / NOTE).read_bytes()
        assert result["content"].encode() == actual and "KCE014_BASIC_MEMORY_WRITE" in result["content"]
        final, _ = parse_note(actual.decode())
        assert final["revision"] == 3 and final["id"] == "KB-KCE014-ROUNDTRIP"
        save(base / "bm-write.json", dict(before_sha256=hashlib.sha256(before).hexdigest(), after_sha256=sha(vault / NOTE), result=result,
             scope="trusted operator overwrites same synthetic draft only; not formal indexer or model publication"))
        print(json.dumps(dict(fixture=str(base), stage="bm-wrote-same-draft", revision=3)), flush=True)
        return
    raise ValueError("unknown stage")


if __name__ == "__main__":
    asyncio.run(main())
