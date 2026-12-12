"""主agent执行的本地合成Git/BM同步子项；不执行Obsidian或修改内部数据库。"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
from kce_core.adapters.basic_memory_cli import BasicMemoryCLI


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_environment(environ):
    # cwd并不能约束GIT_DIR、配置注入或对象目录；不继承任何Git控制变量。
    clean = {key: value for key, value in environ.items() if not key.upper().startswith('GIT_')}
    return dict(clean, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1')


async def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    base = ROOT / 'runtime/kce013' / ('kce014-sync-' + stamp)
    base.mkdir(exist_ok=False)
    output = ROOT / 'docs/evidence' / ('KCE-014-local-sync-' + stamp + '.json')
    hooks = base / 'empty-hooks'
    hooks.mkdir()
    records, checks = [], {}
    started = time.perf_counter()
    source = ROOT / 'packages/kce_core/adapters/basic_memory_cli.py'
    initial_source = sha(source)

    def git(cwd, *args):
        assert Path(cwd).resolve().is_relative_to(base.resolve())
        command = ['git', '-c', 'user.name=KCE Synthetic Test', '-c',
            'user.email=kce-sync@example.invalid', '-c', 'commit.gpgsign=false',
            '-c', 'core.autocrlf=false', '-c', 'core.hooksPath=' + str(hooks),
            '-c', 'init.templateDir=' + str(hooks), '-c', 'protocol.allow=never',
            '-c', 'protocol.file.allow=always', *args]
        env = git_environment(os.environ)
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                                text=True, encoding='utf-8', timeout=60)
        records.append(dict(cwd=str(cwd), command=command, exit_code=result.returncode,
                            stdout=result.stdout, stderr=result.stderr))
        if result.returncode:
            raise RuntimeError('local synthetic Git command failed')
        return result.stdout.strip()

    completed = False
    try:
        remote, a, b = (base / name for name in ('origin.git', 'a', 'b'))
        git(base, 'init', '--bare', '--initial-branch=main', str(remote))
        git(base, 'clone', str(remote), str(a))
        note = a / 'wiki/sync.md'
        note.parent.mkdir()
        note.write_text('---\nid: KB-LOCAL-SYNC\ntitle: Local synthetic sync\n'
            'type: concept\npermalink: wiki/sync\nstatus: draft\nrevision: 1\nembed: false\n'
            '---\n\nlocal_sync_marker_revision_one\n', encoding='utf-8')
        first = BasicMemoryCLI(a, base / 'bm-a')
        await first.index()
        read_one = await first.read('wiki/sync.md')
        checks['official_bm_reads_initial_draft'] = 'local_sync_marker_revision_one' in read_one['content']
        first_hash = sha(note)
        git(a, 'add', 'wiki/sync.md')
        git(a, 'commit', '-m', 'Synthetic draft revision one')
        head_one = git(a, 'rev-parse', 'HEAD')
        git(a, 'push', 'origin', 'main')
        git(base, 'clone', str(remote), str(b))
        second = BasicMemoryCLI(b, base / 'bm-b')
        await second.index()
        read_b_one = await second.read('wiki/sync.md')
        checks['clone_b_same_id_revision_one_and_bytes'] = (
            sha(b / 'wiki/sync.md') == first_hash
            and 'local_sync_marker_revision_one' in read_b_one['content']
            and git(b, 'rev-parse', 'HEAD') == head_one)
        note.write_bytes(note.read_bytes().replace(b'revision: 1', b'revision: 2')
                         .replace(b'marker_revision_one', b'marker_revision_two'))
        second_hash = sha(note)
        git(a, 'add', 'wiki/sync.md')
        git(a, 'commit', '-m', 'Synthetic draft revision two')
        head_two = git(a, 'rev-parse', 'HEAD')
        git(a, 'push', 'origin', 'main')
        git(b, 'pull', '--ff-only', 'origin', 'main')
        checks['push_pull_exact_revision_two'] = (sha(b / 'wiki/sync.md') == second_hash
            and git(b, 'rev-parse', 'HEAD') == head_two and head_one != head_two)
        await second.index()
        read_b_two = await second.read('wiki/sync.md')
        checks['official_bm_other_instance_reads_revision_two'] = (
            'local_sync_marker_revision_two' in read_b_two['content']
            and 'local_sync_marker_revision_one' not in read_b_two['content'])
        rebuild = BasicMemoryCLI(b, base / 'bm-b-fresh-rebuild')
        checks['fresh_rebuild_profile_initially_absent'] = not rebuild.runtime.exists()
        await rebuild.index()
        rebuilt = await rebuild.read('wiki/sync.md')
        checks['fresh_official_index_from_markdown_exact'] = (
            sha(b / 'wiki/sync.md') == second_hash and rebuilt == read_b_two)
        checks['old_profile_preserved'] = second.runtime.is_dir()
        checks['source_unchanged'] = sha(source) == initial_source
        checks['both_remotes_local_only'] = all(
            Path(git(clone, 'remote', 'get-url', 'origin')).resolve() == remote.resolve()
            for clone in (a, b))
        checks['draft_not_published'] = all(b'status: draft' in (clone / 'wiki/sync.md').read_bytes()
                                              for clone in (a, b))
        checks['git_repositories_integrity'] = all(
            git(clone, 'fsck', '--full', '--no-reflogs') == '' for clone in (a, b, remote))
        completed = True
    finally:
        checks['execution_completed'] = completed
        report = dict(observed_at=datetime.now(timezone.utc).isoformat(), fixture=str(base),
            checks=checks, failed=sum(value is not True for value in checks.values()),
            driver_sha256=sha(__file__), git_environment_control_keys=sorted(
                key for key in git_environment(os.environ) if key.upper().startswith('GIT_')),
            source_sha256={str(source.relative_to(ROOT)): initial_source}, git_commands=records,
            elapsed_seconds=time.perf_counter()-started,
            scope='Local bare Git and two same-host clones, public BM 1.0.0 index/read; synthetic draft only. '
                  'Fresh derived profile rebuild, not a real corrupted database experiment; old profile preserved. '
                  'No Obsidian UI, second hardware, human approval, publication or whole A02/A17 acceptance.')
        with output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        print(json.dumps(dict(report=str(output), checks=len(checks), failed=report['failed'])), flush=True)
    assert checks and all(checks.values())


if __name__ == '__main__':
    asyncio.run(main())
