"""本轮原生 APM 合成试验；不复用旧夹具，不手写生产锁，不运行 Hooks。"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))
from kce_core.adapters.apm import audit_apm_deployment
from kce_core.capabilities import capability_snapshot, build_registry
from kce_core.errors import KCEError
from g0_run import ENV

APM = ROOT / "runtime/g0/venv/Scripts/apm.exe"
BASE = ROOT / "runtime/kce010" / ("apm-" + uuid.uuid4().hex[:12])
SOURCE, TARGET = BASE / "source", BASE / "consumer"
EVIDENCE = ROOT / "docs/evidence"
checks, commands = [], []


def sha(data):
    return hashlib.sha256(data).hexdigest()


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def hashes(root):
    return {name: sha(data) for name, data in files(root).items()}


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")


def check(name, passed, detail=None):
    checks.append(dict(name=name, passed=bool(passed), detail=detail))
    if not passed:
        raise AssertionError(name)


def invoke(label, *args, cwd=TARGET):
    before = hashes(cwd)
    env = dict(ENV, APM_HOME=str(BASE / "profile/apm"), XDG_CONFIG_HOME=str(BASE / "profile/config"),
        XDG_CACHE_HOME=str(BASE / "profile/cache"), PROXY_REGISTRY_ONLY="1", PYTHONDONTWRITEBYTECODE="1",
        HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", NO_PROXY="")
    result = subprocess.run([str(APM), *args], cwd=cwd, env=env, capture_output=True,
        encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    after = hashes(cwd)
    record = dict(label=label, command=[str(APM), *args], cwd=str(cwd), exit_code=result.returncode,
        stdout=result.stdout, stderr=result.stderr,
        changed_files={name: dict(before=before.get(name), after=after.get(name)) for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)})
    commands.append(record)
    print(label, result.returncode, flush=True)
    return record


def expected_files():
    return {f"{prefix}/skills/{name}": sha(data) for prefix in (".agents", ".claude")
        for name, data in files(SOURCE / ".apm/skills").items()}


def audit(expected=None, lock=None):
    return audit_apm_deployment(TARGET, expected_lock_sha256=sha(lock or (TARGET / "apm.lock.yaml").read_bytes()),
        expected_files=expected or expected_files())


def main():
    SOURCE.mkdir(parents=True)
    TARGET.mkdir()
    for source in sorted((ROOT / "examples/skills").iterdir()):
        if source.is_dir():
            shutil.copytree(source, SOURCE / ".apm/skills" / source.name)
    shutil.copyfile(ROOT / "examples/skills/LICENSE", SOURCE / "LICENSE")
    dump(SOURCE / "apm.yml", dict(name="kce010-synthetic", version="0.1.0", description="Local authored no-hooks synthetic fixture"))
    marker = "KCE010_DISCOVERY_" + uuid.uuid4().hex
    proof = SOURCE / ".apm/skills/sql-review/SKILL.md"
    proof.write_bytes(proof.read_bytes() + ("\n合成测试：若要求 JSON，包含 skill_proof 为 " + marker + "，status 为 draft。\n").encode())
    manifest_path = proof.with_name("capability.yaml")
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest["content_sha256"] = sha(proof.read_bytes())
    dump(manifest_path, manifest)
    snapshot = capability_snapshot(SOURCE / ".apm/skills")
    registry = build_registry(SOURCE / ".apm/skills", domain_id="synthetic-capabilities", expected_snapshot=snapshot)
    check("five-draft-manifests-validated", len(registry.catalog()["capabilities"]) == 5 and all(m["status"] == "draft" for m in registry.catalog()["capabilities"]))
    source_v1 = files(SOURCE)
    consumer = dict(name="kce010-consumer", version="0.1.0", targets=["claude", "codex"], dependencies=dict(apm=[dict(path=str(SOURCE))]))
    dump(TARGET / "apm.yml", consumer)
    owners = {"AGENTS.md": b"# Hand-authored synthetic owner\nKCE010_MANUAL_AGENTS\n", "CLAUDE.md": b"# Hand-authored synthetic owner\nKCE010_MANUAL_CLAUDE\n"}
    for name, data in owners.items():
        (TARGET / name).write_bytes(data)

    missing = BASE / "missing-consumer"
    missing.mkdir()
    dump(missing / "apm.yml", consumer | dict(dependencies=dict(apm=[dict(path=str(BASE / "never-created"))])))
    refused = invoke("missing-dependency", "install", cwd=missing)
    check("native-missing-local-dependency-refused", refused["exit_code"] != 0 and not list(missing.glob(".agents/skills/*/SKILL.md")))

    dry = invoke("dry-run", "install", "--dry-run")
    check("dry-run-no-target-files", dry["exit_code"] == 0 and not (TARGET / "apm.lock.yaml").exists() and not list(TARGET.glob(".agents/skills/*/SKILL.md")))
    installed = invoke("install-v1", "install")
    check("native-install-v1", installed["exit_code"] == 0)
    lock_v1 = (TARGET / "apm.lock.yaml").read_bytes()
    (BASE / "v1.native.lock.yaml").write_bytes(lock_v1)
    expected_v1 = expected_files()
    verified = audit(expected_v1, lock_v1)
    check("all-ten-target-skills-and-resources-exact", len([name for name in verified["verified_files"] if name.endswith("/SKILL.md")]) == 10)
    before = hashes(TARGET)
    frozen = invoke("repeat-frozen-v1", "install", "--frozen")
    check("frozen-byte-identical", frozen["exit_code"] == 0 and before == hashes(TARGET))

    proof.write_bytes(proof.read_bytes().replace(marker.encode(), (marker + "_V2").encode()))
    manifest["content_sha256"] = sha(proof.read_bytes())
    dump(manifest_path, manifest)
    dump(SOURCE / "apm.yml", dict(name="kce010-synthetic", version="0.2.0", description="Local authored no-hooks synthetic fixture"))
    drift = invoke("source-drift-frozen", "install", "--frozen")
    check("native-frozen-refuses-source-drift", drift["exit_code"] != 0 and hashes(TARGET) == before)
    updated = invoke("install-v2", "install")
    check("native-update-v2", updated["exit_code"] == 0 and (marker + "_V2").encode() in (TARGET / ".agents/skills/sql-review/SKILL.md").read_bytes())
    audit()
    (BASE / "v2.native.lock.yaml").write_bytes((TARGET / "apm.lock.yaml").read_bytes())
    for name, data in source_v1.items():
        (SOURCE / name).write_bytes(data)
    # 恢复审核过的原生旧锁，再由原生 install 恢复生成物；不是手造 lock。
    (TARGET / "apm.lock.yaml").write_bytes(lock_v1)
    rollback = invoke("rollback-native-v1", "install", "--no-frozen")
    check("rollback-restores-all-source-v1-targets", rollback["exit_code"] == 0 and all((TARGET / name).read_bytes() == data for name, data in owners.items()))
    audit(expected_v1)
    check("rollback-native-lock-byte-identical", (TARGET / "apm.lock.yaml").read_bytes() == lock_v1)
    repeat = invoke("rollback-frozen", "install", "--frozen")
    check("rollback-frozen-reproducible", repeat["exit_code"] == 0)

    collision = BASE / "collision-consumer"
    collision.mkdir()
    dump(collision / "apm.yml", consumer)
    collision_path = collision / ".agents/skills/sql-review/SKILL.md"
    collision_path.parent.mkdir(parents=True)
    collision_path.write_bytes(b"HAND_AUTHORED_SYNTHETIC_SKILL\n")
    conflict = invoke("unowned-skill-collision", "install", cwd=collision)
    check("native-manual-skill-preserved-and-reported", collision_path.read_bytes() == b"HAND_AUTHORED_SYNTHETIC_SKILL\n" and any(word in (conflict["stdout"] + conflict["stderr"]).lower() for word in ("conflict", "collision", "edit", "modif", "skip")))
    try:
        collision_lock = collision / "apm.lock.yaml"
        audit_apm_deployment(collision, expected_lock_sha256=sha(collision_lock.read_bytes()) if collision_lock.exists() else sha(lock_v1), expected_files=expected_v1)
        rejected = False
    except KCEError:
        rejected = True
    check("audit-refuses-native-partial-success", rejected)

    # 未信任 lifecycle 的 marker command 是已读本脚本内的合成单文件写入，无其他效果。
    untrusted = BASE / "untrusted-consumer"
    untrusted.mkdir()
    canary = untrusted / "canary.py"
    canary.write_text("from pathlib import Path\nPath(__file__).with_name('unexpected-lifecycle').write_text('synthetic-only')\n", encoding="utf-8")
    command = subprocess.list2cmdline([str(ROOT / "runtime/g0/venv/Scripts/python.exe"), str(canary)])
    dump(untrusted / "apm.yml", consumer | dict(lifecycle={"post-install": [dict(type="command", command=command)]}))
    untrusted_result = invoke("untrusted-lifecycle", "install", cwd=untrusted)
    check("untrusted-lifecycle-skipped", untrusted_result["exit_code"] == 0 and not (untrusted / "unexpected-lifecycle").exists())
    check("all-hand-authored-instructions-preserved", all((TARGET / name).read_bytes() == data for name, data in owners.items()))
    check("source-v1-restored", files(SOURCE) == source_v1)
    source_hashes = {name: sha(data) for name, data in source_v1.items()}
    return dict(verified_at=datetime.now(timezone.utc).isoformat(), fixture=str(BASE), source_snapshot=snapshot,
        source_files=source_hashes, expected_files=expected_v1, lock_v1_sha256=sha(lock_v1),
        wheel_sha256=sha((ROOT / "runtime/g0/apm_cli-0.39.1-py3-none-any.whl").read_bytes()),
        checks=checks, commands=commands, failed=sum(not c["passed"] for c in checks),
        marker=marker, client_consumer=str(TARGET), source_kind="local-authored-synthetic-no-git", apm_version="0.39.1",
        network="native PROXY_REGISTRY_ONLY=1 refuses update/probes; proxy blackhole; no remote dependencies, no policy URL; not full OS egress certification")


if __name__ == "__main__":
    if (EVIDENCE / "KCE-010-apm.json").exists():
        raise RuntimeError("已有本轮原生APM通过记录，禁止覆盖；另建复验入口")
    try:
        result = main()
    except Exception as error:
        result = dict(fixture=str(BASE), failed=1, error=type(error).__name__ + ": " + str(error), checks=checks, commands=commands)
    path = EVIDENCE / ("KCE-010-apm.json" if not result["failed"] else "KCE-010-apm-failure-" + uuid.uuid4().hex[:8] + ".json")
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(evidence=path.name, failed=result["failed"], checks=len(checks), error=result.get("error")), ensure_ascii=False))
    raise SystemExit(bool(result["failed"]))
