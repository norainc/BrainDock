"""KCE-018：离线合成企业 SSO/OIDC JWT 验签器；失败关闭，拒绝无签名/错域/过期/已撤令牌。"""
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json

from ..errors import KCEError
from .store import EnterpriseStore, SENSITIVITY_LEVELS

VALID_ROLES = frozenset({"reader", "contributor", "reviewer", "admin"})
MAX_CLOCK_SKEW_SECONDS = 60


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(text + pad)
    except Exception:
        raise KCEError("FORBIDDEN", "令牌编码无效") from None


def hash_principal(domain_id: str, subject: str) -> str:
    return hashlib.sha256(f"{domain_id}:{subject}".encode("utf-8")).hexdigest()


def issue_synthetic_token(
    *,
    signing_key: bytes,
    claims: dict,
    header: dict | None = None,
    sign: bool = True,
) -> str:
    """仅用于离线合成测试签发 HS256 OIDC 风格令牌。"""
    hdr = dict(header or {"alg": "HS256", "typ": "JWT"})
    h_seg = _b64url_encode(json.dumps(hdr, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(claims, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    if not sign:
        return f"{h_seg}.{p_seg}."
    sig = hmac.new(signing_key, signing_input, hashlib.sha256).digest()
    return f"{h_seg}.{p_seg}.{_b64url_encode(sig)}"


@dataclass(frozen=True)
class EnterprisePrincipal:
    domain_id: str
    principal_hash: str
    jti: str
    roles: tuple[str, ...]
    groups: tuple[str, ...]
    clearance: str


class EnterpriseAuthVerifier:
    """绑定单一企业域、签发者、受众与密钥的合成 OIDC 校验器。"""

    def __init__(
        self,
        *,
        domain_id: str,
        issuer: str,
        audience: str,
        signing_key: bytes,
        store: EnterpriseStore,
        clock=None,
    ):
        if store.domain_id != domain_id:
            raise KCEError("FORBIDDEN", "认证存储不属于当前企业域")
        if not isinstance(signing_key, (bytes, bytearray)) or len(signing_key) < 32:
            raise KCEError("INVALID_ARGUMENT", "企业签名密钥至少需要 32 字节")
        self.domain_id = domain_id
        self.issuer = issuer
        self.audience = audience
        self._key = bytes(signing_key)
        self.store = store
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def verify_token(self, token: str) -> EnterprisePrincipal:
        if not isinstance(token, str) or token.count(".") != 2:
            raise KCEError("FORBIDDEN", "令牌结构无效")
        h_seg, p_seg, s_seg = token.split(".")
        if not s_seg:
            raise KCEError("FORBIDDEN", "拒绝未签名令牌")
        try:
            header = json.loads(_b64url_decode(h_seg).decode("utf-8"))
            claims = json.loads(_b64url_decode(p_seg).decode("utf-8"))
        except Exception:
            raise KCEError("FORBIDDEN", "令牌负载解析失败") from None

        if not isinstance(header, dict) or header.get("alg") != "HS256":
            raise KCEError("FORBIDDEN", "不支持或非法的令牌签名算法")
        expected_sig = hmac.new(self._key, f"{h_seg}.{p_seg}".encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64url_decode(s_seg)
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise KCEError("FORBIDDEN", "令牌签名校验失败")

        if not isinstance(claims, dict):
            raise KCEError("FORBIDDEN", "令牌声明无效")
        if claims.get("iss") != self.issuer or claims.get("aud") != self.audience:
            raise KCEError("FORBIDDEN", "令牌签发者或受众不匹配")
        if claims.get("domain_id") != self.domain_id:
            raise KCEError("FORBIDDEN", "拒绝跨域企业令牌")

        now_ts = int(self._clock().astimezone(timezone.utc).timestamp())
        exp = claims.get("exp")
        iat = claims.get("iat")
        if type(exp) is not int or type(iat) is not int:
            raise KCEError("FORBIDDEN", "令牌缺少有效时间声明")
        if now_ts >= exp or iat > now_ts + MAX_CLOCK_SKEW_SECONDS:
            raise KCEError("FORBIDDEN", "令牌已过期或签发时间异常")

        sub = claims.get("sub")
        jti = claims.get("jti")
        roles = claims.get("roles")
        groups = claims.get("groups", [])
        clearance = claims.get("clearance", "public")
        if not isinstance(sub, str) or not sub.strip() or not isinstance(jti, str) or not jti.strip():
            raise KCEError("FORBIDDEN", "令牌缺少主体或唯一标识")
        if not isinstance(roles, list) or not roles or any(r not in VALID_ROLES for r in roles):
            raise KCEError("FORBIDDEN", "令牌角色无效")
        if not isinstance(groups, list) or any(not isinstance(g, str) or not g.strip() for g in groups):
            raise KCEError("FORBIDDEN", "令牌组声明无效")
        if clearance not in SENSITIVITY_LEVELS:
            raise KCEError("FORBIDDEN", "令牌密级声明无效")

        p_hash = hash_principal(self.domain_id, sub)
        if self.store.is_token_revoked(jti) or self.store.is_principal_revoked(p_hash):
            raise KCEError("FORBIDDEN", "令牌或主体已被即时撤销")

        return EnterprisePrincipal(
            domain_id=self.domain_id,
            principal_hash=p_hash,
            jti=jti,
            roles=tuple(sorted(set(roles))),
            groups=tuple(sorted(set(groups))),
            clearance=clearance,
        )
