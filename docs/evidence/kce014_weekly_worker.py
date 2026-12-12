"""真实P0 report CLI周窗口读回后暂停；仅验收hook，不改产品。"""
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'packages'), str(ROOT / 'docs/evidence')]
from kce_core.errors import KCEError
from kce_core.observatory.store import EventStore
from kce_core.cli import main as cli_main
from kce014_full_authority_import import checked


def main():
    assert sys.flags.isolated
    config, barrier = checked(Path(sys.argv[1])), checked(Path(sys.argv[2]))
    day = date.fromisoformat(sys.argv[3])
    assert config.parent.parent == ROOT / 'runtime/kce012'
    assert barrier == config.parent / 'runtime/week-report'
    original = EventStore.read_events
    used = False
    def held(self, start, end):
        nonlocal used
        assert not used and self.domain_id == 'synthetic-harness' and self.root == config.parent / 'runtime'
        assert start == (day - timedelta(days=6)).isoformat() + 'T00:00:00Z'
        assert end == (day + timedelta(days=1)).isoformat() + 'T00:00:00Z'
        rows = original(self, start, end)
        assert rows
        used = True
        raw = json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        with (barrier / 'ready.tmp').open('x', encoding='utf-8') as file:
            json.dump(dict(pid=os.getpid(), phase='after_real_week_read_before_aggregate',
                domain=self.domain_id, utc_start=start, utc_end_exclusive=end, row_count=len(rows),
                rows_sha256=hashlib.sha256(raw).hexdigest(), ready_at=datetime.now(timezone.utc).isoformat()), file)
        assert not (barrier / 'ready.json').exists()
        os.replace(barrier / 'ready.tmp', barrier / 'ready.json')
        started = time.monotonic()
        while not (barrier / 'release').exists():
            if time.monotonic() - started > 30:
                raise KCEError('UNAVAILABLE', '受控验收等待超时')
            time.sleep(0.01)
        checked(barrier / 'release')
        return rows
    EventStore.read_events = held
    args = ['report', '--config', str(config), '--period', 'week', '--date', day.isoformat()]
    result = cli_main(args)
    with (barrier / 'cli-completed.json').open('x', encoding='utf-8') as file:
        json.dump(dict(pid=os.getpid(), exit_code=result, actual_cli_arguments=args,
            completed_at=datetime.now(timezone.utc).isoformat()), file)
    return result


if __name__ == '__main__':
    try:
        result = main()
    except Exception as failure:
        print(json.dumps(dict(ok=False, failure_type=type(failure).__name__, phase='weekly_test_worker')))
        result = 1
    sys.exit(result)
