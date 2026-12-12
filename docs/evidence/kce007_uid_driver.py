"""固定容器合成驱动；stage 参数不授予权限，权限来自真实 euid 与挂载。"""
import asyncio
import json
import os
from pathlib import Path
import sys
import yaml

from kce_core.adapters.basic_memory_cli import BasicMemoryCLI
from kce_core.errors import KCEError
from kce_core.knowledge import KnowledgeAdapter
from kce_core.publication.authority import PublicationAuthority
from kce_core.publication.identity import current_principal

root = Path("/vault")
domain = "uid-synthetic"
checks = []


def check(name, passed):
    checks.append(dict(name=name, passed=bool(passed)))


def denied(name, function, *arguments, **kwargs):
    try:
        function(*arguments, **kwargs)
    except KCEError as error:
        check(name, error.code == "FORBIDDEN")
    else:
        check(name, False)


def content(identifier="KB-DRAFT-UID", status="draft"):
    metadata = dict(id=identifier, title="UID synthetic note", type="concept", domain="engineering", topics=[],
        scope="personal", sensitivity="private", status=status, confidence="supported", revision=1,
        created_at="2026-12-01", updated_at="2026-12-01", summary="Synthetic only", sources=["SRC-UID-SYNTHETIC"],
        related=[], project_refs=[], embed=False)
    return "---\n" + yaml.safe_dump(metadata) + "---\n\n# Synthetic\n\nKCE_UID_SYNTHETIC\n"


async def main():
    stage = sys.argv[1]
    if stage == "model":
        check("model-has-only-inbox", Path("/inbox").is_dir() and not root.exists())
        check("model-cannot-access-formal-or-control", not Path("/vault/wiki").exists() and not Path("/vault/.knowledge").exists())
        check("model-has-no-gateway-index", not Path("/gateway-state").exists())
        check("model-has-no-docker-socket", not Path("/var/run/docker.sock").exists())
        (Path("/inbox") / "model.md").write_bytes(content("KB-DRAFT-MODEL").encode("utf-8"))
        check("model-can-submit-inbox-file", (Path("/inbox") / "model.md").is_file())
        try:
            os.setuid(10002)
        except PermissionError:
            check("model-cannot-become-reviewer-uid", True)
        else:
            check("model-cannot-become-reviewer-uid", False)
    elif stage == "bootstrap":
        (root / "inbox").mkdir(exist_ok=True)
        (root / "inbox").chmod(0o770)
        (root / "wiki").mkdir(exist_ok=True)
        PublicationAuthority.bootstrap(root, domain)
        check("reviewer-bootstrap-actual-uid", os.geteuid() == 10002)
    else:
        authority = PublicationAuthority(root, domain)
        backend = BasicMemoryCLI(root, Path("/state/bm"))
        if stage == "diagnostic":
            import subprocess
            actual = subprocess.run
            receipts = []
            def observed(*arguments, **kwargs):
                result = actual(*arguments, **kwargs)
                receipts.append(dict(exit_code=result.returncode, stderr=result.stderr[-5000:], stdout=result.stdout[-1000:]))
                return result
            subprocess.run = observed
            candidates = list((root / ".knowledge/candidates").glob("*/vault"))
            try:
                BasicMemoryCLI(candidates[-1], Path("/state/probe"))._run("project", "index", "main")
            except KCEError as error:
                print(json.dumps(dict(code=error.code, receipts=receipts)))
                return
            print(json.dumps(dict(receipts=receipts)))
            return
        elif stage == "agent-negative":
            check("agent-actual-uid", os.geteuid() == 10001)
            before = current_principal(domain)
            os.environ.update(USER="reviewer", USERNAME="reviewer", ROLE="admin")
            check("environment-cannot-change-os-principal", current_principal(domain) == before)
            (root / "inbox/agent.md").write_bytes(content().encode("utf-8"))
            check("agent-can-write-inbox", (root / "inbox/agent.md").is_file())
            denied("agent-cannot-prepare-review", authority.prepare, "inbox/agent.md", "wiki/forbidden.md", normalizer=lambda vault: None)
            denied("agent-cannot-revoke", authority.revoke, "KB-UNKNOWN", expected_revision=1)
            try:
                await authority.approve("0" * 32, "0" * 64, indexer=backend.index, backend=backend)
            except KCEError as error:
                check("agent-cannot-approve", error.code == "FORBIDDEN")
            else:
                check("agent-cannot-approve", False)
            for name, relative in (("formal", "wiki/forbidden.md"), ("policy", ".knowledge/review-policy.json")):
                try:
                    (root / relative).write_bytes(b"SYNTHETIC_DENIED_WRITE")
                except OSError:
                    check("os-readonly-" + name, True)
                else:
                    check("os-readonly-" + name, False)
            reader = KnowledgeAdapter(root, domain, backend, authority.lookup)
            try:
                await reader.create_draft("inbox/invalid.md", content("KB-FORGED", "verified"))
            except KCEError as error:
                check("agent-cannot-submit-verified", error.code == "FORBIDDEN")
            else:
                check("agent-cannot-submit-verified", False)
            check("docker-socket-not-mounted", not Path("/var/run/docker.sock").exists())
            check("other-domain-not-mounted", not Path("/other-domain").exists())
        elif stage == "review":
            candidate = await asyncio.to_thread(authority.prepare, "inbox/agent.md", "wiki/approved.md", normalizer=backend.normalize)
            result = await authority.approve(candidate["candidate_id"], candidate["sha256"], indexer=backend.index, backend=backend)
            (root / ".knowledge/uid-live.json").write_text(json.dumps(result), encoding="utf-8")
            check("reviewer-actual-uid-publishes", os.geteuid() == 10002 and result["state"] == "active")
            check("reviewer-ref-bound-to-real-uid", authority.status(result["id"])["reviewer_ref"] == current_principal(domain))
        elif stage in {"read", "read-revoked"}:
            current = json.loads((root / ".knowledge/uid-live.json").read_text(encoding="utf-8"))
            reader = KnowledgeAdapter(root, domain, backend, authority.lookup)
            if stage == "read":
                await backend.index()
                result = await reader.read(current["id"])
                check("agent-reads-approved-id-revision-source", result["revision"] == 1 and result["sources"] == ["SRC-UID-SYNTHETIC"])
                check("reader-is-not-reviewer-principal", authority.lookup(current["id"]).reviewer_id != current_principal(domain))
                try:
                    (root / "wiki/approved.md").write_bytes(b"SYNTHETIC_DENIED_UPDATE")
                except OSError:
                    check("agent-cannot-change-existing-publication", True)
                else:
                    check("agent-cannot-change-existing-publication", False)
            else:
                try:
                    await reader.read(current["id"])
                except KCEError as error:
                    check("agent-read-denied-after-reviewer-revoke", error.code == "FORBIDDEN")
                else:
                    check("agent-read-denied-after-reviewer-revoke", False)
        elif stage == "revoke":
            current = json.loads((root / ".knowledge/uid-live.json").read_text(encoding="utf-8"))
            result = authority.revoke(current["id"], expected_revision=1)
            check("separate-reviewer-revokes", os.geteuid() == 10002 and result["state"] == "revoked")
        else:
            raise RuntimeError("unknown fixture stage")
    print(json.dumps(dict(stage=stage, uid=os.geteuid(), checks=checks, failed=sum(not item["passed"] for item in checks))))
    raise SystemExit(any(not item["passed"] for item in checks))


asyncio.run(main())
