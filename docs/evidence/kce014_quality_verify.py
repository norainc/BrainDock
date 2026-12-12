"""主agent独立读取198份原生答案逐题核证；不复用评测器评分函数。"""
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'runtime/kce014/quality-independent-20261206T040928Z'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def main():
    report_path = ROOT / 'docs/evidence/KCE-014-quality-independent-0174-20261206.json'
    assert sha(report_path) == 'be3809812f664c3a07094f5da890dea0133333ff8706c27ae566bbbd81857370'
    report = read(report_path)
    manifest = read(ROOT / 'runtime/kce014-quality-recovery-map-20261206.json')
    assert len(manifest['recoveries']) == 1 and manifest['recoveries'][0]['job_index'] == 159
    recovery = manifest['recoveries'][0]
    jobs, scoring = read(BASE / 'jobs.json')['jobs'], read(BASE / 'scoring.json')
    assert len(jobs) == 198 and len(scoring['tasks']) == 33
    task_map = {task['label']: task for task in scoring['tasks']}
    contexts = {system: {row['label']: row for row in rows}
                for system, rows in scoring['contexts'].items()}
    results, cells, usage, latencies, distinct_quotes = [], defaultdict(list), defaultdict(list), defaultdict(list), set()
    errors = []
    for index, job in enumerate(jobs):
        path = Path(recovery['replacement']) if index == 159 else BASE / 'results' / f'job-{index:03d}.json'
        record = read(path)
        events = record['parsed']['events']
        messages = [event['item']['text'] for event in events if event.get('type') == 'item.completed'
                    and event.get('item', {}).get('type') == 'agent_message']
        turns = [event for event in events if event.get('type') == 'turn.completed']
        assert len(messages) == len(turns) == 1
        assert not any(event.get('type') in ('error', 'turn.failed') for event in events)
        assert record['exit_code'] == 0 and record['input_unchanged'] is True
        answer = json.loads(messages[0])
        task = task_map[job['task_label']]
        evidence = {row['id']: row['content'] for row in contexts[job['system']][task['label']]['evidence']}
        correct = (set(answer) == {'label', 'ids', 'quotes', 'abstain', 'conflict'}
                   and answer['label'] == job['answer_label']
                   and len(answer['ids']) == len(set(answer['ids']))
                   and set(answer['ids']) == set(task['expected'])
                   and len(answer['quotes']) == len(answer['ids'])
                   and answer['abstain'] is (not bool(task['expected']))
                   and answer['conflict'] is (task['label'] == 'conflicting-claims'))
        for identifier, quote in zip(answer['ids'], answer['quotes']):
            correct = correct and isinstance(quote, str) and bool(quote) and quote in evidence.get(identifier, '')
            correct = correct and task['query'].casefold() in quote.casefold()
            distinct_quotes.add(quote)
        if task['label'] == 'conflicting-claims':
            joined = ' '.join(answer['quotes']).casefold()
            correct = correct and 'affirmative' in joined and 'negative' in joined
        if not correct:
            errors.append(index)
        key = (job['round'], job['system'])
        cells[key].append(bool(correct))
        usage[key].append(turns[0]['usage'])
        latencies[key].append(record['elapsed_seconds'])
        results.append(dict(job_index=index, round=job['round'], system=job['system'],
            task_label=task['label'], result_sha256=sha(path), correct=bool(correct), answer=answer))
    summaries = []
    for cell in report['cells']:
        key = (cell['round'], cell['system'])
        correct = sum(cells[key])
        assert len(cells[key]) == 33 and correct == cell['correct']
        summaries.append(dict(round=key[0], system=key[1], denominator=33, correct=correct))
    for system, summary in report['usage'].items():
        observed = [row for key, rows in usage.items() if key[1] == system for row in rows]
        assert len(observed) == 99
        for name in ('input_tokens', 'cached_input_tokens', 'output_tokens'):
            assert summary['sums'][name] == sum(row[name] for row in observed)
            assert summary['medians'][name] == statistics.median(row[name] for row in observed)
    original = read(BASE / 'results/job-159.json')
    assert original['parsed']['answer'] is None and original['parsed']['usage'] == []
    assert sha(BASE / 'results/job-159.json') == recovery['original_failure_sha256']
    assert report['native_attempts_including_quota_interruptions'] == 199
    ci = read(ROOT / 'docs/evidence/KCE-014-tests-snapshot-20261205.json')
    ci_current = all(sha(ROOT / path) == digest for path, digest in ci['input_files'].items())
    product = read(ROOT / 'docs/evidence/KCE-014-full-snapshot-input-20261205.json')
    archive_path = ROOT / 'docs/evidence' / product['archive']
    assert sha(archive_path) == product['source_sha']
    with zipfile.ZipFile(archive_path) as archive:
        archive_current = (len(archive.namelist()) == len(product['files']) + 1
            and set(archive.namelist()) == set(product['files']) | {'input-manifest.json'}
            and json.loads(archive.read('input-manifest.json')) == product['files'] and all(
            sha(ROOT / path) == digest == hashlib.sha256(archive.read(path)).hexdigest()
            for path, digest in product['files'].items()))
    print(json.dumps(dict(ci_current=ci_current, archive_current=archive_current, incorrect_indices=errors,
        ci_drift=[path for path, digest in ci['input_files'].items() if sha(ROOT / path) != digest],
        archive_drift=[path for path, digest in product['files'].items() if sha(ROOT / path) != digest])))
    assert ci_current and archive_current and not errors
    out = dict(verified_at=datetime.now(timezone.utc).isoformat(), driver_sha256=sha(__file__),
        aggregate_sha256=sha(report_path), prepared_sha256=sha(BASE / 'prepared-manifest.json'),
        recovery_map_sha256=sha(ROOT / 'runtime/kce014-quality-recovery-map-20261206.json'),
        checks=dict(raw_198_answers_independently_rechecked=not errors,
            six_fixed_33_denominators=True, native_usage_sums_and_medians_match=True,
            original_quota_failure_retained=True, actual_attempts_199=True,
            current_ci_inputs_unchanged=ci_current, current_product_archive_bytes_unchanged=archive_current),
        failed=len(errors), cells=summaries, individually_rechecked_answers=results,
        distinct_source_quotes=sorted(distinct_quotes), human_review='Not tested; this is principal AI verification',
        scope='Independent native source-quote/ID/abstention/conflict rule checks only, not general task quality, human review, knowledge+tools Token, uninterrupted end-to-end latency, Composer or A06/A12/G1/G2 acceptance')
    destination = ROOT / 'docs/evidence/KCE-014-quality-verified-0174-20261206.json'
    with destination.open('x', encoding='utf-8') as stream:
        json.dump(out, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(dict(failed=out['failed'], checks=out['checks'], cells=summaries,
                         distinct_source_quotes=out['distinct_source_quotes']), ensure_ascii=False))


if __name__ == '__main__':
    main()
