"""对已恢复现场实际构造批准权威；不以空grant回调替代认证。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.errors import KCEError
from kce_core.publication.authority import PublicationAuthority


def main():
    report_path = ROOT / "docs/evidence/KCE-014-recovery-replay-20261202.json"
    report = json.loads(report_path.read_bytes())
    restored = Path(report["fixture"]) / "domain/knowledge"
    assert restored.resolve().is_relative_to((ROOT / "runtime/kce013").resolve())
    source_path = ROOT / "runtime/kce013/disaster-20261201T132926/knowledge/.knowledge/publications.json"
    raw = source_path.read_bytes()
    records = json.loads(raw)["records"]
    checks = dict(restored_control_absent=not (restored / ".knowledge").exists(),
        seed_revocation_nonempty=len(records) == 1 and next(iter(records.values()))["state"] == "revoked")
    try:
        PublicationAuthority(restored, "synthetic-disaster")
        checks["actual_authority_refuses_without_current_policy"] = False
    except KCEError as error:
        checks["actual_authority_refuses_without_current_policy"] = error.code == "UNAVAILABLE"
    checks["source_unchanged"] = source_path.read_bytes() == raw
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), checks=checks,
        replay_sha256=hashlib.sha256(report_path.read_bytes()).hexdigest(),
        source_state_sha256=hashlib.sha256(raw).hexdigest(),
        scope="补验现存恢复目录真实PublicationAuthority启动拒绝及非空seed撤权；未重做RTO/RPO或恢复")
    destination = ROOT / "docs/evidence/KCE-014-recovery-authority-20261202.json"
    with destination.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    assert all(checks.values()), checks
    print(json.dumps(dict(checks=len(checks), passed=True, report=str(destination))))


if __name__ == "__main__":
    main()
