"""验收专用有限secret形状扫描；不宣称全面DLP，不返回匹配原文。"""
import re

VERSION = 'kce014-shapes-1'
MAX_BYTES = 8 * 1024 * 1024
RULES = (
    ('private_key_header', r'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    ('aws_access_id', r'(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])'),
    ('github_classic', r'(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{36}(?![A-Za-z0-9])'),
    ('github_fine_grained', r'(?<![A-Za-z0-9])github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}(?![A-Za-z0-9])'),
    ('sk_key_shape', r'(?<![A-Za-z0-9])sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,256}(?![A-Za-z0-9_-])'),
    ('bearer_value', r'(?i)\bauthorization[ \t]*:[ \t]*bearer[ \t]+[A-Za-z0-9._~+/-]{12,512}={0,2}'),
    ('password_assignment', r'''(?i)\b(?:password|passwd|client_secret|api_key|access_token)[ \t]*[:=][ \t]*["'][^"'\r\n]{8,256}["']'''),
    ('credential_url', r'(?i)\b[a-z][a-z0-9+.-]{1,24}://[^\s/:@]{1,128}:[^\s/@]{1,256}@'),
)
COMPILED = tuple((name, re.compile(pattern)) for name, pattern in RULES)


def scan(raw):
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise ValueError('scan input type or byte budget invalid')
    try:
        text = raw.decode('utf-8')
    except UnicodeError:
        raise ValueError('scan input is not UTF8') from None
    results = []
    for name, expression in COMPILED:
        count = sum(1 for _ in expression.finditer(text))
        if count:
            results.append(dict(rule=name, count=count))
    return results
