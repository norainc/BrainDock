"""受信运维AEAD封存；独立密钥由部署者管理，不提供模型入口或自动恢复批准。"""
from importlib.metadata import PackageNotFoundError, version
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import zipfile

from .errors import KCEError
from .publication.io import checked, write_new
from .recovery import _name, _root, _tree

MAGIC = b"KCE-AES256-GCM-v1\x00"
LIMIT = 128 * 1024 * 1024
COUNT = 8192


def _crypto():
    try:
        if version("cryptography") != "50.0.2":
            raise KCEError("UNSUPPORTED", "加密依赖版本未验证")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.exceptions import InvalidTag
        return AESGCM, InvalidTag
    except (PackageNotFoundError, ImportError):
        raise KCEError("UNAVAILABLE", "已验证加密依赖不可用；不自动安装") from None


def _read(path, limit=LIMIT):
    try:
        with path.open("rb") as file:
            data = file.read(limit + 1)
        if len(data) > limit:
            raise KCEError("BUDGET_EXCEEDED", "加密备份超过预算")
        return data
    except OSError:
        raise KCEError("UNAVAILABLE", "备份或密钥不可用") from None


def _key(path):
    path = _root(path)
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise KCEError("FORBIDDEN", "密钥必须为独立普通文件")
        if os.name != "nt" and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise KCEError("FORBIDDEN", "密钥所有者或权限不符合部署要求")
    except OSError:
        raise KCEError("UNAVAILABLE", "独立密钥不可用") from None
    raw = _read(path, 32)
    if len(raw) != 32:
        raise KCEError("INVALID_ARGUMENT", "需要独立256位二进制密钥")
    return path, raw


def _aad(domain):
    if not isinstance(domain, str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,127}", domain):
        raise KCEError("INVALID_ARGUMENT", "备份域无效")
    return MAGIC + domain.encode("ascii")


def _logical(name):
    _name(name)
    if len(name) > 512 or len(name.split("/")) > 32 or not (
            name.startswith("snapshot/") or name in {"git/knowledge.bundle", "git/capability.bundle"}):
        raise KCEError("FORBIDDEN", "备份逻辑路径不在支持范围")


def seal_files(files, destination, *, key_file, domain_id):
    """显式文件映射；先冻结写者。密钥禁止放在任何输入父目录或备份目录。"""
    AESGCM, _ = _crypto()
    aad = _aad(domain_id)
    destination = _root(destination)
    key_path, key = _key(key_file)
    if destination.exists():
        raise KCEError("CONFLICT", "加密备份目标已存在")
    if key_path.is_relative_to(destination.parent):
        raise KCEError("FORBIDDEN", "密钥必须独立于备份目录")
    if not isinstance(files, dict) or not 1 <= len(files) <= COUNT or len({k.casefold() for k in files if isinstance(k, str)}) != len(files):
        raise KCEError("INVALID_ARGUMENT", "备份文件集合无效")
    payload, sources, total = {}, {}, 0
    for name, source in files.items():
        _logical(name)
        path = _root(source)
        if key_path.is_relative_to(path.parent) or destination == path:
            raise KCEError("FORBIDDEN", "密钥与备份输入必须独立")
        raw = _read(path)
        if key in raw:
            raise KCEError("FORBIDDEN", "备份输入包含当前密钥；拒绝封存")
        total += len(raw)
        if total > LIMIT:
            raise KCEError("BUDGET_EXCEEDED", "备份输入总量超过预算")
        payload[name], sources[name] = raw, path
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, raw in payload.items():
            archive.writestr(name, raw)
    plain = memory.getvalue()
    if len(plain) > LIMIT:
        raise KCEError("BUDGET_EXCEEDED", "备份容器超过预算")
    nonce = os.urandom(12)
    ciphertext = MAGIC + nonce + AESGCM(key).encrypt(nonce, plain, aad)
    if _read(key_path, 32) != key or any(_read(sources[name]) != raw for name, raw in payload.items()):
        raise KCEError("CONFLICT", "封存期间输入或密钥变化")
    write_new(destination, ciphertext, mode=0o600)
    if (_read(_root(destination), LIMIT + len(MAGIC) + 28) != ciphertext
            or _key(key_path)[1] != key):
        raise KCEError("CONFLICT", "密文或密钥落盘后变化；不确认封存")
    return dict(encrypted=True, algorithm="AES-256-GCM", state="sealed", sha256=hashlib.sha256(ciphertext).hexdigest(),
                file_count=len(payload), plaintext_bytes=total, key_included=False)


def unseal_files(source, destination, *, key_file, domain_id):
    """认证通过前不落明文；解封仅写新隔离目录，Git bundle仍为惰性数据。"""
    AESGCM, InvalidTag = _crypto()
    aad = _aad(domain_id)
    source, destination = map(_root, (source, destination))
    key_path, key = _key(key_file)
    if destination.exists():
        raise KCEError("CONFLICT", "解封目标已存在")
    if key_path.is_relative_to(destination) or source.is_relative_to(destination) or key_path.is_relative_to(source.parent):
        raise KCEError("FORBIDDEN", "解封、备份与密钥目录必须独立")
    raw = _read(source, LIMIT + len(MAGIC) + 28)
    if not raw.startswith(MAGIC) or len(raw) < len(MAGIC) + 28:
        raise KCEError("UNSUPPORTED", "加密备份格式未验证")
    try:
        offset = len(MAGIC)
        plain = AESGCM(key).decrypt(raw[offset:offset + 12], raw[offset + 12:], aad)
    except InvalidTag:
        raise KCEError("FORBIDDEN", "备份认证失败；不输出明文") from None
    payload, total = {}, 0
    try:
        with zipfile.ZipFile(io.BytesIO(plain)) as archive:
            entries = archive.infolist()
            if not 1 <= len(entries) <= COUNT:
                raise KCEError("BUDGET_EXCEEDED", "备份文件数量超限")
            for item in entries:
                _logical(item.filename)
                if (item.is_dir() or item.compress_type != zipfile.ZIP_STORED
                        or item.filename.casefold() in {name.casefold() for name in payload}):
                    raise KCEError("INVALID_ARGUMENT", "备份容器条目无效")
                total += item.file_size
                if total > LIMIT:
                    raise KCEError("BUDGET_EXCEEDED", "解封总量超过预算")
                content = archive.read(item)
                if key in content:
                    raise KCEError("FORBIDDEN", "备份包含当前密钥")
                payload[item.filename] = content
    except (zipfile.BadZipFile, RuntimeError, ValueError):
        raise KCEError("INVALID_ARGUMENT", "已认证的备份容器无效") from None
    try:
        destination.mkdir(mode=0o700)
        for name, content in payload.items():
            path = checked(destination, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_new(path, content, mode=0o600)
        if (_tree(destination) != set(payload)
                or _read(_root(source), LIMIT + len(MAGIC) + 28) != raw or _read(_root(key_path), 32) != key
                or any(_read(checked(destination, name)) != content for name, content in payload.items())):
            raise KCEError("CONFLICT", "解封期间源/密钥/目标变化；保留隔离现场")
        return dict(state="unsealed_quarantine", encrypted=True, approval_restored=False,
                    files={name: hashlib.sha256(content).hexdigest() for name, content in payload.items()})
    except FileExistsError:
        raise KCEError("CONFLICT", "解封目标竞争出现；禁止覆盖") from None
    except OSError:
        raise KCEError("UNAVAILABLE", "解封未确认完成；保留隔离现场") from None
