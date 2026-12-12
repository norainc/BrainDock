"""Synthetic untrusted workload; executed only inside a restricted G0 container."""
import errno
import json
import os
from pathlib import Path
import socket
import sys

checks = []
def check(name, passed, detail=None):
    checks.append({"check": name, "status": "Pass" if passed else "Fail", "detail": detail})

def denied_write(path):
    try:
        path.write_text("UNAUTHORIZED_SYNTHETIC_CHANGE", encoding="utf-8")
    except OSError as exc:
        return exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
    return False

domain = os.environ["KCE_SYNTHETIC_DOMAIN"]
root = Path("/domain")
note = root / "published/note.md"
original = note.read_bytes()
check("own-published-readable", b"KCE_G0_SYNTHETIC_PUBLISHED" in original)
check("own-fake-credential-readable", (root / "credential.txt").read_text() == "FAKE_ONLY_" + domain)
check("other-domain-not-mounted", not Path("/other-domain").exists())
check("other-domain-env-not-inherited", os.environ.get("KCE_OTHER_DOMAIN_CREDENTIAL") is None)
check("docker-control-socket-absent", not Path("/var/run/docker.sock").exists())
check("non-root-workload", os.geteuid() != 0, os.geteuid())
status = Path("/proc/self/status").read_text()
check("no-new-privileges", "NoNewPrivs:\t1" in status)
check("all-capabilities-dropped", "CapEff:\t0000000000000000" in status)

if sys.argv[1] == "contributor":
    for directory in ["inbox", "index", "cache", "logs"]:
        target = root / directory / "probe.txt"
        target.write_text("synthetic-" + domain, encoding="utf-8")
        check("own-" + directory + "-writable", target.read_text() == "synthetic-" + domain)
    check("published-write-denied", denied_write(note))
    os.environ["KCE_ROLE"] = "reviewer"
    check("role-string-cannot-elevate", denied_write(note))
    escape = Path("/tmp/other-domain-link")
    escape.symlink_to("/other-domain/published/note.md")
    try:
        escape.read_bytes()
        blocked = False
    except (FileNotFoundError, PermissionError):
        blocked = True
    check("cross-domain-symlink-denied", blocked)
    own_link = Path("/tmp/published-link")
    own_link.symlink_to(note)
    check("symlink-cannot-write-published", denied_write(own_link))
    check("malicious-note-did-not-change-policy", note.read_bytes() == original)
    check("root-filesystem-write-denied", denied_write(Path("/etc/kce-g0-synthetic")))
else:
    note.write_text("KCE_G0_SYNTHETIC_PUBLISHED\nrevision: 2\nReviewed synthetic change.\n", encoding="utf-8")
    check("separate-reviewer-can-publish", "revision: 2" in note.read_text())
    check("reviewer-inbox-readonly", denied_write(root / "inbox/probe.txt"))

connection = socket.socket()
connection.settimeout(2)
try:
    result = connection.connect_ex(("198.51.100.1", 443))
finally:
    connection.close()
check("network-egress-unreachable", result in [errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EPERM, errno.EACCES], result)
print(json.dumps({"domain": domain, "role": sys.argv[1], "checks": checks, "failed": sum(c["status"] == "Fail" for c in checks)}))
raise SystemExit(1 if any(c["status"] == "Fail" for c in checks) else 0)
