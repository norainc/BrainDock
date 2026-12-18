"""KCE-018：独立安全评审准备度报告；显式区分离线合成验证与企业生产授权。"""


def build_enterprise_readiness_report(*, domain_id: str, synthetic_checks_passed: bool) -> dict:
    """生成企业安全评审准备度摘要；绝不将合成测试冒充企业上线授权或通过 G2/G3。"""
    return dict(
        domain_id=domain_id,
        mode="offline_synthetic_preparation",
        synthetic_checks_passed=bool(synthetic_checks_passed),
        enterprise_production_authorized=False,
        independent_security_review="pending",
        g2_approved=False,
        g3_approved=False,
        real_company_data_connected=False,
        required_before_production=[
            "G2 MVP gate sign-off (A06/A12/A02/A17/cross-harness)",
            "G3 P1 weekly governance sign-off (A15/A16)",
            "Independent security review of SSO/OIDC IdP, OS ACLs, DLP, and network egress",
            "Explicit company IT/security authorization and isolated enterprise infrastructure",
        ],
    )
