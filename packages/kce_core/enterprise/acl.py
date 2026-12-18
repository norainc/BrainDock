"""KCE-018：文档级 ACL、企业 RBAC、即时撤权、模型出口与备份恢复访问门禁。"""
from datetime import datetime, timezone

from ..errors import KCEError
from .auth import EnterprisePrincipal
from .store import EnterpriseStore, SENSITIVITY_LEVELS

ACTION_ROLES = {
    "read": frozenset({"reader", "contributor", "reviewer", "admin"}),
    "draft": frozenset({"contributor", "reviewer", "admin"}),
    "publish": frozenset({"reviewer", "admin"}),
    "revoke": frozenset({"reviewer", "admin"}),
    "admin_policy": frozenset({"admin"}),
}


class EnterpriseAccessController:
    """默认拒绝的企业访问控制器；所有允许与拒绝均写入防篡改审计链。"""

    def __init__(
        self,
        store: EnterpriseStore,
        *,
        allowed_model_providers: tuple[str, ...] = (),
        clock=None,
    ):
        self.store = store
        self.allowed_model_providers = frozenset(allowed_model_providers)
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _audit(self, principal: EnterprisePrincipal, action: str, resource_id: str, decision: str, reason: str) -> None:
        self.store.append_audit(
            principal_hash=principal.principal_hash,
            action=action,
            resource_id=resource_id,
            decision=decision,
            reason_code=reason,
            occurred_at=self._clock().astimezone(timezone.utc).isoformat(),
        )

    def _check_domain_and_active(self, principal: EnterprisePrincipal, action: str, resource_id: str) -> None:
        if principal.domain_id != self.store.domain_id:
            self._audit(principal, action, resource_id, "deny", "cross_domain")
            raise KCEError("FORBIDDEN", "禁止跨域访问")
        if self.store.is_token_revoked(principal.jti) or self.store.is_principal_revoked(principal.principal_hash):
            self._audit(principal, action, resource_id, "deny", "principal_or_token_revoked")
            raise KCEError("FORBIDDEN", "主体或令牌已撤销")

    def set_document_acl(
        self,
        actor: EnterprisePrincipal,
        document_id: str,
        *,
        allowed_principals: list[str] | None = None,
        allowed_groups: list[str] | None = None,
        sensitivity: str = "private",
    ) -> dict:
        self._check_domain_and_active(actor, "set_acl", document_id)
        if "admin" not in actor.roles:
            self._audit(actor, "set_acl", document_id, "deny", "admin_required")
            raise KCEError("FORBIDDEN", "仅企业管理员可配置文档 ACL")
        acl = self.store.upsert_document_acl(
            document_id,
            allowed_principals=allowed_principals,
            allowed_groups=allowed_groups,
            sensitivity=sensitivity,
        )
        self._audit(actor, "set_acl", document_id, "allow", "ok")
        return acl

    def revoke_document(self, actor: EnterprisePrincipal, document_id: str, *, reason: str = "revoked") -> dict:
        self._check_domain_and_active(actor, "revoke_document", document_id)
        if not (set(actor.roles) & ACTION_ROLES["revoke"]):
            self._audit(actor, "revoke_document", document_id, "deny", "reviewer_or_admin_required")
            raise KCEError("FORBIDDEN", "仅审核者或管理员可撤销文档")
        epoch = self.store.revoke_document(document_id)
        self._audit(actor, "revoke_document", document_id, "allow", reason[:64])
        return dict(document_id=document_id, revoked=True, access_epoch=epoch)

    def authorize_document(self, principal: EnterprisePrincipal, document_id: str, *, action: str) -> dict:
        if action not in ACTION_ROLES:
            raise KCEError("INVALID_ARGUMENT", "不支持的文档动作")
        self._check_domain_and_active(principal, action, document_id)
        if not (set(principal.roles) & ACTION_ROLES[action]):
            self._audit(principal, action, document_id, "deny", "insufficient_role")
            raise KCEError("FORBIDDEN", "角色权限不足")
        acl = self.store.get_document_acl(document_id)
        if acl is None or acl["domain_id"] != self.store.domain_id:
            self._audit(principal, action, document_id, "deny", "missing_or_foreign_acl")
            raise KCEError("FORBIDDEN", "缺少同域文档 ACL，默认拒绝")
        if acl["revoked"]:
            self._audit(principal, action, document_id, "deny", "document_revoked")
            raise KCEError("FORBIDDEN", "文档已被即时撤销")
        if SENSITIVITY_LEVELS.index(principal.clearance) < SENSITIVITY_LEVELS.index(acl["sensitivity"]):
            self._audit(principal, action, document_id, "deny", "insufficient_clearance")
            raise KCEError("FORBIDDEN", "主体密级不足")
        principal_match = principal.principal_hash in acl["allowed_principals"]
        group_match = bool(set(principal.groups) & set(acl["allowed_groups"]))
        if not (principal_match or group_match):
            self._audit(principal, action, document_id, "deny", "acl_not_matched")
            raise KCEError("FORBIDDEN", "主体不在文档 ACL 白名单中")
        epoch = self.store.current_access_epoch()
        self._audit(principal, action, document_id, "allow", "ok")
        return dict(allowed=True, document_id=document_id, action=action, access_epoch=epoch)

    def check_model_egress(self, principal: EnterprisePrincipal, *, provider: str) -> dict:
        self._check_domain_and_active(principal, "model_egress", provider)
        if provider not in self.allowed_model_providers:
            self._audit(principal, "model_egress", provider, "deny", "provider_not_authorized")
            raise KCEError("FORBIDDEN", "模型供应商未获企业域出口许可")
        self._audit(principal, "model_egress", provider, "allow", "ok")
        return dict(allowed=True, provider=provider, domain_id=self.store.domain_id)

    def check_backup_access(self, principal: EnterprisePrincipal, *, target_domain: str, operation: str) -> dict:
        if operation not in {"backup", "restore"}:
            raise KCEError("INVALID_ARGUMENT", "备份操作类型无效")
        self._check_domain_and_active(principal, operation, target_domain)
        if "admin" not in principal.roles:
            self._audit(principal, operation, target_domain, "deny", "admin_required")
            raise KCEError("FORBIDDEN", "仅企业管理员可执行备份与恢复")
        if target_domain != self.store.domain_id:
            self._audit(principal, operation, target_domain, "deny", "cross_domain_backup_denied")
            raise KCEError("FORBIDDEN", "禁止跨域备份或恢复")
        self._audit(principal, operation, target_domain, "allow", "ok")
        return dict(allowed=True, operation=operation, domain_id=self.store.domain_id)
