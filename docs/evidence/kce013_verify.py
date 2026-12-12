"""亲核部分交付、真实现场与只读旧Git；不完成任务或覆盖历史证据。"""
import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.publication.authority import PublicationAuthority
from kce_core.reconciliation import require_clean_git


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    target = ROOT / "docs/evidence" / (sys.argv[1] if len(sys.argv) > 1 else "KCE-013-delivery-verification.json")
    assert target.parent == ROOT / "docs/evidence" and target.suffix == ".json" and not target.exists(), "本证据目录的新JSON文件名才可运行"
    evidence = ROOT / "docs/evidence"
    ci = json.loads((evidence / "KCE-013-tests-final.json").read_text(encoding="utf-8"))
    live = json.loads((evidence / "KCE-013-live-final.json").read_text(encoding="utf-8"))
    checks = dict(ci_200_exit0=ci["exit_code"] == 0 and ci["test_count"] == 200 and ci["input_unchanged"],
        ci_no_skip="skipped=" not in ci["stderr"], live_12=live["failed"] == 0 and len(live["checks"]) == 12 and all(live["checks"].values()))
    checks["ci_sources_current"] = all(digest(ROOT / name) == checksum for name, checksum in ci["input_files"].items())
    fixture = Path(live["fixture"])
    assert fixture.is_relative_to(ROOT / "runtime/kce013")
    snapshot = fixture / "runtime/snapshots/recovery"
    checks["trusted_manifest_matches"] = digest(snapshot / "manifest.json") == live["snapshot"]["manifest_sha256"]
    checks["source_restored_note_same"] = digest(fixture / "vault/wiki/note.md") == digest(fixture / "restored/knowledge/wiki/note.md") == live["source_sha256"]
    original = PublicationAuthority(fixture / "vault", "synthetic-recovery")
    restored = PublicationAuthority(fixture / "restored/knowledge", "synthetic-recovery")
    checks["original_revoked_stays_revoked"] = original.lookup(live["original_asset"]) is None
    checks["restored_old_id_not_approved"] = restored.lookup(live["original_asset"]) is None
    checks["restored_new_test_id_revoked"] = restored.lookup(live["newly_reviewed_asset"]) is None
    checks["receipt_exact"] = digest(fixture / "restored/audit/.knowledge/publications.json") == digest(snapshot / "knowledge/.knowledge/publications.json")
    # 仅复核既有G0合成仓库，不clone/init/commit/merge，不访问远端。
    git_root = ROOT / "runtime/g0/obsidian-loop/vault-c"
    before = {path.name: digest(path) for path in git_root.glob("*.md")}
    revision = require_clean_git(git_root)
    checks["existing_synthetic_git_readonly"] = (revision == "93229a68eba13f65ab669d844a46e13706061fd1"
        and before == {path.name: digest(path) for path in git_root.glob("*.md")})
    source_files = {name: digest(ROOT / name) for name in (
        "packages/kce_core/recovery.py", "tests/test_recovery.py", "docs/evidence/kce013_live.py",
        "docs/evidence/kce013_verify.py", "docs/evidence/KCE-013.md", "docs/evidence/KCE-013-review.md",
        "README.md", "docs/19-ADR.md", "docs/20-OPERATIONS.md", "docs/21-TRACEABILITY.md",
        "docs/superpowers/plans/2026-12-01-kce013-recovery.md")}
    result = dict(verified_at=datetime.now(timezone.utc).isoformat(), checks=checks,
        failed=sum(not value for value in checks.values()), source_files=source_files,
        historical_git_revision=revision, task_completed=False, acceptance_A17="Not tested in full",
        limitations=["Git conflict new writes not authorized", "plaintext staging, no encryption/independent key/real-device ACL or full RTO/RPO"])
    with target.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(json.dumps(dict(checks=len(checks), failed=result["failed"])))
    assert result["failed"] == 0


if __name__ == "__main__":
    main()
