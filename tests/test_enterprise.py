"""KCE-018：离线合成企业 SSO/OIDC、文档级 ACL/RBAC、即时撤权、防篡改审计链与独立安全评审边界测试。"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from kce_core.errors import KCEError

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
SIGNING_KEY = b"synthetic-kce018-hmac-key-32-bytes!!"


class EnterpriseGovernanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "runtime")
        self.addCleanup(self.temp.cleanup)
        self.runtime_root = Path(self.temp.name) / "runtime"
        self.runtime_root.mkdir()

    def test_sso_oidc_verifier_rejects_forged_expired_wrong_domain_and_revoked_tokens(self):
        from kce_core.enterprise import EnterpriseAuthVerifier, EnterpriseStore, issue_synthetic_token

        store = EnterpriseStore(self.runtime_root, "corp-demo", create=True)
        verifier = EnterpriseAuthVerifier(
            domain_id="corp-demo",
            issuer="https://sso.synthetic.invalid",
            audience="kce-corp-demo",
            signing_key=SIGNING_KEY,
            store=store,
            clock=lambda: NOW,
        )

        # Unsigned / alg=none rejected
        unsigned = issue_synthetic_token(
            signing_key=SIGNING_KEY,
            header={"alg": "none", "typ": "JWT"},
            claims=dict(
                sub="alice@synthetic.invalid",
                jti="tok-none",
                iss="https://sso.synthetic.invalid",
                aud="kce-corp-demo",
                domain_id="corp-demo",
                roles=["reader"],
                groups=["eng"],
                clearance="private",
                iat=int(NOW.timestamp()),
                exp=int((NOW + timedelta(minutes=15)).timestamp()),
            ),
            sign=False,
        )
        with self.assertRaises(KCEError) as e_none:
            verifier.verify_token(unsigned)
        self.assertEqual(e_none.exception.code, "FORBIDDEN")

        # Tampered signature rejected
        valid_tok = issue_synthetic_token(
            signing_key=SIGNING_KEY,
            claims=dict(
                sub="alice@synthetic.invalid",
                jti="tok-1",
                iss="https://sso.synthetic.invalid",
                aud="kce-corp-demo",
                domain_id="corp-demo",
                roles=["reader"],
                groups=["eng"],
                clearance="private",
                iat=int(NOW.timestamp()),
                exp=int((NOW + timedelta(minutes=15)).timestamp()),
            ),
        )
        tampered = valid_tok[:-4] + ("AAAA" if valid_tok[-4:] != "AAAA" else "BBBB")
        with self.assertRaises(KCEError) as e_sig:
            verifier.verify_token(tampered)
        self.assertEqual(e_sig.exception.code, "FORBIDDEN")

        # Wrong domain rejected
        wrong_dom = issue_synthetic_token(
            signing_key=SIGNING_KEY,
            claims=dict(
                sub="alice@synthetic.invalid",
                jti="tok-cross",
                iss="https://sso.synthetic.invalid",
                aud="kce-corp-demo",
                domain_id="personal-demo",
                roles=["reader"],
                groups=["eng"],
                clearance="private",
                iat=int(NOW.timestamp()),
                exp=int((NOW + timedelta(minutes=15)).timestamp()),
            ),
        )
        with self.assertRaises(KCEError) as e_dom:
            verifier.verify_token(wrong_dom)
        self.assertEqual(e_dom.exception.code, "FORBIDDEN")

        # Expired token rejected
        expired = issue_synthetic_token(
            signing_key=SIGNING_KEY,
            claims=dict(
                sub="alice@synthetic.invalid",
                jti="tok-exp",
                iss="https://sso.synthetic.invalid",
                aud="kce-corp-demo",
                domain_id="corp-demo",
                roles=["reader"],
                groups=["eng"],
                clearance="private",
                iat=int((NOW - timedelta(hours=2)).timestamp()),
                exp=int((NOW - timedelta(minutes=1)).timestamp()),
            ),
        )
        with self.assertRaises(KCEError) as e_exp:
            verifier.verify_token(expired)
        self.assertEqual(e_exp.exception.code, "FORBIDDEN")

        # Valid token succeeds
        principal = verifier.verify_token(valid_tok)
        self.assertEqual(principal.domain_id, "corp-demo")
        self.assertEqual(principal.roles, ("reader",))
        self.assertEqual(principal.groups, ("eng",))

        # Immediate token revocation invalidates immediately
        store.revoke_token("tok-1", reason="logout")
        with self.assertRaises(KCEError) as e_rev:
            verifier.verify_token(valid_tok)
        self.assertEqual(e_rev.exception.code, "FORBIDDEN")

    def test_document_acl_rbac_immediate_revocation_egress_and_backup_gates(self):
        from kce_core.enterprise import (
            EnterpriseAccessController,
            EnterpriseAuthVerifier,
            EnterpriseStore,
            issue_synthetic_token,
        )

        store = EnterpriseStore(self.runtime_root, "corp-demo", create=True)
        verifier = EnterpriseAuthVerifier(
            domain_id="corp-demo",
            issuer="https://sso.synthetic.invalid",
            audience="kce-corp-demo",
            signing_key=SIGNING_KEY,
            store=store,
            clock=lambda: NOW,
        )
        ctrl = EnterpriseAccessController(
            store,
            allowed_model_providers=("internal-approved-llm",),
            clock=lambda: NOW,
        )

        reader = verifier.verify_token(
            issue_synthetic_token(
                signing_key=SIGNING_KEY,
                claims=dict(
                    sub="reader@synthetic.invalid",
                    jti="tok-r",
                    iss="https://sso.synthetic.invalid",
                    aud="kce-corp-demo",
                    domain_id="corp-demo",
                    roles=["reader"],
                    groups=["eng"],
                    clearance="private",
                    iat=int(NOW.timestamp()),
                    exp=int((NOW + timedelta(minutes=15)).timestamp()),
                ),
            )
        )
        admin = verifier.verify_token(
            issue_synthetic_token(
                signing_key=SIGNING_KEY,
                claims=dict(
                    sub="admin@synthetic.invalid",
                    jti="tok-a",
                    iss="https://sso.synthetic.invalid",
                    aud="kce-corp-demo",
                    domain_id="corp-demo",
                    roles=["admin", "reviewer"],
                    groups=["sec"],
                    clearance="confidential",
                    iat=int(NOW.timestamp()),
                    exp=int((NOW + timedelta(minutes=15)).timestamp()),
                ),
            )
        )

        # Default deny when document has no ACL
        with self.assertRaises(KCEError) as e_no_acl:
            ctrl.authorize_document(reader, "KB-MISSING", action="read")
        self.assertEqual(e_no_acl.exception.code, "FORBIDDEN")

        # Non-admin cannot set ACL
        with self.assertRaises(KCEError) as e_set:
            ctrl.set_document_acl(reader, "KB-1", allowed_groups=["eng"], sensitivity="private")
        self.assertEqual(e_set.exception.code, "FORBIDDEN")

        # Admin sets ACL for KB-1 (private, group eng) and KB-TOP (confidential, group sec)
        ctrl.set_document_acl(admin, "KB-1", allowed_groups=["eng"], sensitivity="private")
        ctrl.set_document_acl(admin, "KB-TOP", allowed_groups=["sec"], sensitivity="confidential")

        # Reader can read KB-1, cannot publish KB-1, cannot read KB-TOP
        decision = ctrl.authorize_document(reader, "KB-1", action="read")
        self.assertTrue(decision["allowed"])
        with self.assertRaises(KCEError):
            ctrl.authorize_document(reader, "KB-1", action="publish")
        with self.assertRaises(KCEError):
            ctrl.authorize_document(reader, "KB-TOP", action="read")

        # Immediate document revocation bumps epoch and denies reader immediately
        epoch_before = store.current_access_epoch()
        ctrl.revoke_document(admin, "KB-1", reason="leak_suspected")
        self.assertGreater(store.current_access_epoch(), epoch_before)
        with self.assertRaises(KCEError):
            ctrl.authorize_document(reader, "KB-1", action="read")

        # Model egress gate: unauthorized provider denied, approved provider allowed
        with self.assertRaises(KCEError) as e_egress:
            ctrl.check_model_egress(reader, provider="public-cloud-unapproved")
        self.assertEqual(e_egress.exception.code, "FORBIDDEN")
        self.assertTrue(ctrl.check_model_egress(reader, provider="internal-approved-llm")["allowed"])

        # Backup/restore gate: non-admin denied, cross-domain denied, admin same-domain allowed
        with self.assertRaises(KCEError):
            ctrl.check_backup_access(reader, target_domain="corp-demo", operation="backup")
        with self.assertRaises(KCEError):
            ctrl.check_backup_access(admin, target_domain="personal-demo", operation="restore")
        self.assertTrue(ctrl.check_backup_access(admin, target_domain="corp-demo", operation="backup")["allowed"])

    def test_tamper_evident_audit_chain_secret_rejection_isolation_and_readiness_boundaries(self):
        from kce_core.enterprise import EnterpriseStore, build_enterprise_readiness_report

        store = EnterpriseStore(self.runtime_root, "corp-demo", create=True)

        # Wrong domain refused
        with self.assertRaises(KCEError) as e_dom:
            EnterpriseStore(self.runtime_root, "other-domain", create=False)
        self.assertEqual(e_dom.exception.code, "FORBIDDEN")

        # Raw body / secret fields refused in audit metadata
        with self.assertRaises(KCEError) as e_sec:
            store.append_audit(
                principal_hash="a" * 64,
                action="read",
                resource_id="KB-1",
                decision="allow",
                reason_code="ok",
                occurred_at=NOW.isoformat(),
                extra={"raw_query": "SECRET_QUERY"},
            )
        self.assertEqual(e_sec.exception.code, "INVALID_ARGUMENT")

        store.append_audit(
            principal_hash="a" * 64,
            action="read",
            resource_id="KB-1",
            decision="allow",
            reason_code="ok",
            occurred_at=NOW.isoformat(),
        )
        store.append_audit(
            principal_hash="b" * 64,
            action="read",
            resource_id="KB-TOP",
            decision="deny",
            reason_code="insufficient_clearance",
            occurred_at=NOW.isoformat(),
        )
        verified = store.verify_audit_chain()
        self.assertEqual(verified["entries"], 2)
        self.assertTrue(verified["chain_valid"])

        # Direct SQLite tampering breaks hash chain and raises CONFLICT
        with closing(sqlite3.connect(self.runtime_root / "enterprise.sqlite3")) as conn:
            conn.execute("UPDATE audit_log SET decision='allow' WHERE resource_id='KB-TOP'")
            conn.commit()
        with self.assertRaises(KCEError) as e_tamper:
            store.verify_audit_chain()
        self.assertEqual(e_tamper.exception.code, "CONFLICT")

        # Readiness report explicitly preserves unapproved enterprise/G2/G3 gates
        readiness = build_enterprise_readiness_report(
            domain_id="corp-demo",
            synthetic_checks_passed=True,
        )
        self.assertFalse(readiness["enterprise_production_authorized"])
        self.assertEqual(readiness["independent_security_review"], "pending")
        self.assertFalse(readiness["g2_approved"])
        self.assertFalse(readiness["g3_approved"])
        self.assertFalse(readiness["real_company_data_connected"])


if __name__ == "__main__":
    unittest.main()
