"""ADR-051 合成发布版本原型，独立于产品及 Basic Memory。"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
from statistics import median
from time import perf_counter
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]


class Refused(Exception):
    pass


def checked_note(vault, relative):
    parts = relative.split('/')
    if (not parts or any(part in ('', '.', '..') or '\\' in part or ':' in part for part in parts)
            or not relative.endswith('.md')):
        raise Refused('invalid_path')
    path = vault.joinpath(*parts)
    try:
        for component in (path, *path.parents):
            info = os.lstat(component)
            if (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 1024
                    or getattr(info, 'st_reparse_tag', 0)):
                raise Refused('reparse_path')
        if not path.is_file():
            raise Refused('invalid_file')
        return path.read_bytes()
    except OSError:
        raise Refused('unavailable_path') from None


def open_reader(database):
    return sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, isolation_level=None)


def state(connection):
    row = connection.execute('SELECT epoch, generation FROM current WHERE singleton=1').fetchone()
    if row is None:
        raise Refused('missing_state')
    return row


def publish(database, vault, count, epoch, fail=False):
    started = perf_counter()
    records = []
    for index in range(count):
        identifier = f'note-{index:04}'
        relative = f'{identifier}.md'
        raw = checked_note(vault, relative)
        records.append((epoch, identifier, relative, sha256(raw).hexdigest(), 1))
    with closing(sqlite3.connect(database)) as connection:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.executemany('INSERT INTO approved VALUES(?,?,?,?,?)', records)
            connection.execute('UPDATE current SET epoch=?, generation=generation+1 WHERE singleton=1', (epoch,))
            if fail:
                raise Refused('interrupted_activation')
    return (perf_counter() - started) * 1000


def query(database, vault, identifiers, mutate=None):
    with closing(open_reader(database)) as connection:
        connection.execute('BEGIN')
        initial = state(connection)
        records = []
        for identifier in identifiers:
            record = connection.execute(
                'SELECT relative, digest, active FROM approved WHERE epoch=? AND id=?',
                (initial[0], identifier)).fetchone()
            if record is None or record[2] != 1:
                raise Refused('unapproved')
            raw = checked_note(vault, record[0])
            if sha256(raw).hexdigest() != record[1]:
                raise Refused('content_changed')
            records.append((identifier, *record))
    if mutate:
        mutate()
    with closing(open_reader(database)) as connection:
        connection.execute('BEGIN')
        if state(connection) != initial:
            raise Refused('state_changed')
        for identifier, relative, digest, active in records:
            current = connection.execute(
                'SELECT relative, digest, active FROM approved WHERE epoch=? AND id=?',
                (initial[0], identifier)).fetchone()
            if current != (relative, digest, active):
                raise Refused('approval_changed')
            if sha256(checked_note(vault, relative)).hexdigest() != digest:
                raise Refused('content_changed')
    return [identifier for identifier, *_ in records]


def change(database, sql, parameters=()):
    with closing(sqlite3.connect(database)) as connection:
        with connection:
            connection.execute(sql, parameters)


def expected_refusal(action, reason):
    try:
        action()
    except Refused as error:
        return str(error) == reason
    return False


def prepare_case(base, count):
    directory = base / str(count)
    vault = directory / 'vault'
    vault.mkdir(parents=True)
    for index in range(count):
        (vault / f'note-{index:04}.md').write_bytes(f'Synthetic note {index}\n'.encode())
    database = directory / 'derived.sqlite3'
    with closing(sqlite3.connect(database)) as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.executescript('''
            CREATE TABLE current(singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch INTEGER, generation INTEGER);
            CREATE TABLE approved(epoch INTEGER, id TEXT, relative TEXT, digest TEXT, active INTEGER,
                                  PRIMARY KEY(epoch,id));
            INSERT INTO current VALUES(1,0,0);
        ''')
    ids = [f'note-{index:04}' for index in range(5)]
    checks = {}
    checks['missing_approval_refused'] = expected_refusal(lambda: query(database, vault, ids), 'unapproved')
    checks['traversal_refused'] = expected_refusal(lambda: checked_note(vault, '../outside.md'), 'invalid_path')
    publish_ms = publish(database, vault, count, 1)
    checks['failed_activation_refused'] = expected_refusal(
        lambda: publish(database, vault, count, 2, fail=True), 'interrupted_activation')
    with closing(open_reader(database)) as connection:
        checks['activation_rollback_atomic'] = (state(connection) == (1, 1)
            and connection.execute('SELECT count(*) FROM approved WHERE epoch=2').fetchone() == (0,))
    checks['mid_read_revoke_refused'] = expected_refusal(
        lambda: query(database, vault, ids, lambda: change(database,
            'UPDATE approved SET active=0 WHERE epoch=1 AND id=?', (ids[0],))), 'approval_changed')
    change(database, 'UPDATE approved SET active=1 WHERE epoch=1 AND id=?', (ids[0],))
    checks['mid_read_epoch_switch_refused'] = expected_refusal(
        lambda: query(database, vault, ids, lambda: publish(database, vault, count, 2)), 'state_changed')
    note = vault / 'note-0000.md'
    original = note.read_bytes()
    checks['mid_read_content_change_refused'] = expected_refusal(
        lambda: query(database, vault, ids, lambda: note.write_bytes(b'synthetic changed\n')), 'content_changed')
    note.write_bytes(original)
    checks['missing_state_refused'] = expected_refusal(
        lambda: query(database, vault, ids, lambda: change(database, 'DELETE FROM current')), 'missing_state')
    change(database, 'INSERT INTO current VALUES(1,2,2)')
    invalid_database = directory / 'invalid-derived.sqlite3'
    invalid_database.write_bytes(b'Synthetic invalid SQLite database\n')
    try:
        query(invalid_database, vault, ids)
    except sqlite3.DatabaseError:
        checks['unreadable_database_aborts'] = True
    else:
        checks['unreadable_database_aborts'] = False
    target = vault / 'synthetic-link.md'
    try:
        target.symlink_to(note)
    except OSError as error:
        link_test = dict(status='unavailable', error_type=type(error).__name__,
                         fallback='traversal_refused 测试覆盖受控非法路径拒绝')
    else:
        checks['actual_symlink_refused'] = expected_refusal(lambda: checked_note(vault, target.name), 'reparse_path')
        link_test = dict(status='tested')
    assert checks and all(checks.values()), checks
    before = {name: sha256(checked_note(vault, name)).hexdigest() for name in (f'{identifier}.md' for identifier in ids)}
    with closing(open_reader(database)) as connection:
        checks['index_integrity'] = connection.execute('PRAGMA quick_check').fetchone() == ('ok',)
        checks['two_epochs_retained'] = connection.execute('SELECT count(*) FROM approved').fetchone() == (2 * count,)
        plan = connection.execute('EXPLAIN QUERY PLAN SELECT relative,digest,active FROM approved WHERE epoch=? AND id=?', (2, ids[0])).fetchall()
        checks['primary_key_index_used'] = any(
            'SEARCH approved USING INDEX sqlite_autoindex_approved_1' in row[3]
            and 'epoch=? AND id=?' in row[3] for row in plan)
    assert all(checks.values()), checks
    return dict(records=count, candidates=len(ids), publication_ms=publish_ms,
                samples_ms=[], checks=checks, link_test=link_test, query_plan=plan,
                input_content_sha256=before, output_ids=ids)


def main():
    base = ROOT / 'runtime/kce014' / ('publication-epoch-probe-' + uuid4().hex)
    base.mkdir(parents=True, exist_ok=False)
    results = [prepare_case(base, count) for count in (100, 1000)]
    for _ in range(3):
        for result in results:
            directory = base / str(result['records'])
            assert query(directory / 'derived.sqlite3', directory / 'vault', result['output_ids']) == result['output_ids']
    order = []
    for round_number in range(1, 37):
        sequence = results if round_number % 2 else list(reversed(results))
        for position, result in enumerate(sequence, 1):
            directory = base / str(result['records'])
            started = perf_counter()
            actual = query(directory / 'derived.sqlite3', directory / 'vault', result['output_ids'])
            elapsed = (perf_counter() - started) * 1000
            assert actual == result['output_ids']
            result['samples_ms'].append(elapsed)
            order.append(dict(round=round_number, position=position, records=result['records'], elapsed_ms=elapsed))
    for result in results:
        samples = result['samples_ms']
        result.update(repeats=len(samples), p50_ms=median(samples),
                      p95_ms=sorted(samples)[math.ceil(.95 * len(samples)) - 1])
        vault = base / str(result['records']) / 'vault'
        result['checks']['selected_content_unchanged'] = all(
            sha256(checked_note(vault, name)).hexdigest() == digest
            for name, digest in result['input_content_sha256'].items())
        assert all(result['checks'].values()), result['checks']
    report = dict(task='KCE-014', design='ADR-051', observed_at=datetime.now(timezone.utc).isoformat(),
                  fixture=str(base), driver_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  scope='独立合成派生SQLite模型，只验证受控版本写入、候选哈希和新鲜终检。OS写入保护、真实KCE/BM、完整并发线性化和端到端p95仍需验证。',
                  warmup_repeats_per_size=3, measurement_order=order, results=results)
    report['p95_ratio_1000_to_100'] = report['results'][1]['p95_ms'] / report['results'][0]['p95_ms']
    with (base / 'report.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
