"""A07显式unknown feedback补验；新合成SQLite，仅用官方EventStore接口。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'packages'))
from kce_core.observatory.store import EventStore
from kce_core.observatory.report import build_report
from kce_core.observatory.heat import HeatService


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    base = ROOT / 'runtime/kce014/unknown-feedback-20261208'
    base.mkdir(exist_ok=False)
    now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    store = EventStore(base, 'kce014-feedback', create=True, clock=lambda: now)
    sources = (list((ROOT / 'packages/kce_core').rglob('*.py')) + list((ROOT / 'specs').glob('*.json'))
        + list((ROOT / 'migrations').glob('*.sql')) + [Path(__file__)])
    hashes = {p.relative_to(ROOT).as_posix(): sha(p) for p in sources}
    core = dict(request_id='req-feedback-001', domain='kce014-feedback', harness='synthetic',
        occurred_at=now.isoformat(), latency_ms=None, tokens_in=None, tokens_out=None, work_ref=None,
        event_type='knowledge.feedback', asset_kind='knowledge', asset_id='KB-FEEDBACK-001', revision='1',
        evidence_kind='explicit_eval', result_code='unknown')
    search = core | dict(event_id='evt-feedback-search', event_type='knowledge.searched',
        asset_id=None, revision=None, evidence_kind='observed', result_code='ok')
    unknown = core | dict(event_id='evt-feedback-unknown')
    checks, completed, reports = {}, False, {}
    try:
        checks['search_recorded'] = store.append(search) == 'recorded'
        checks['explicit_unknown_feedback_recorded'] = store.append(unknown) == 'recorded'
        checks['exact_unknown_replay_idempotent'] = store.append(unknown) == 'duplicate'
        actual = store.read_events('2026-12-08T00:00:00Z', '2026-12-09T00:00:00Z')
        checks['actual_unknown_row_retained'] = (len(actual) == 2
            and sum(r['event_type'] == 'knowledge.feedback' and r['result_code'] == 'unknown'
                and r['evidence_kind'] == 'explicit_eval' for r in actual) == 1)
        before = build_report(store, day='2026-12-08')
        reports['unknown_only'] = before
        checks['unknown_feedback_not_success_or_known_coverage'] = (before['search_requests'] == 1
            and before['feedback_requests'] == 0 and before['feedback_coverage'] == 0
            and before['effective_hit_rate'] is None and before['task_success_rate'] is None)
        heat = HeatService(store, 'kce014-feedback').lookup('KB-FEEDBACK-001', '1', now)
        checks['unknown_feedback_contributes_no_heat'] = heat.known is False and heat.weighted_usage == 0 and heat.heat == 0
        checks['unknown_does_not_become_read_or_applied'] = before['retrieved_events'] == 0 and before['applied_events'] == 0
        checks['unknown_report_recomputes_exactly'] = before == build_report(store, day='2026-12-08')
        # 正对照防止“所有反馈都丢掉”也通过；同request的unknown不抵消明确useful。
        useful = core | dict(event_id='evt-feedback-useful', result_code='useful')
        checks['explicit_useful_recorded'] = store.append(useful) == 'recorded'
        after = build_report(store, day='2026-12-08')
        reports['with_explicit_useful'] = after
        checks['useful_control_counts_only_known_feedback'] = (after['feedback_requests'] == 1
            and after['feedback_coverage'] == 1 and after['effective_hit_rate'] == 1)
        heat = HeatService(store, 'kce014-feedback').lookup('KB-FEEDBACK-001', '1', now)
        checks['useful_control_has_exact_heat_contribution'] = heat.known is True and heat.weighted_usage == 3
        checks['aggregates_have_no_event_or_asset_identifiers'] = all(
            marker not in json.dumps(reports) for marker in ('req-feedback-001', 'KB-FEEDBACK-001', 'evt-feedback'))
        checks['all_code_inputs_unchanged'] = all(sha(ROOT / name) == digest for name, digest in hashes.items())
        completed = True
    finally:
        checks['execution_completed'] = completed
        destination = ROOT / 'docs/evidence/KCE-014-unknown-feedback-20261208.json'
        with destination.open('x', encoding='utf-8') as file:
            json.dump(dict(checks=checks, failed=sum(v is not True for v in checks.values()),
                fixture=str(base), reports=reports, source_sha256=hashes,
                scope='真实新合成SQLite显式unknown feedback/幂等/零成功零heat及useful正对照；'
                      '非MCP/模型/真人反馈/长期运维或完整G1/G2认证。'), file, ensure_ascii=False, indent=2)
        print(json.dumps(dict(checks=len(checks), failed=sum(v is not True for v in checks.values()))))
    assert completed and all(checks.values())


if __name__ == '__main__':
    main()
