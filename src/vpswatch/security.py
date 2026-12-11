"""Password hashing, secret encryption at rest and session tokens."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .errors import ConfigError

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if stored.startswith(("scrypt:", "pbkdf2:")):
        return _verify_werkzeug(password, stored)
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual.hex(), digest)


def needs_rehash(stored: str) -> bool:
    """Hashes imported from v0.6 (werkzeug format) are replaced after the next successful login."""
    return not stored.startswith("scrypt$")


def _verify_werkzeug(password: str, stored: str) -> bool:
    """werkzeug.security formats, as stored by v0.6: "scrypt:n:r:p$salt$hex" and "pbkdf2:sha256:iter$salt$hex"."""
    try:
        method, salt, digest = stored.split("$", 2)
        parts = method.split(":")
        if parts[0] == "scrypt":
            n, r, p = (int(x) for x in parts[1:4])
            actual = hashlib.scrypt(password.encode(), salt=salt.encode(), n=n, r=r, p=p, maxmem=132 * n * r * p)
        elif parts[0] == "pbkdf2":
            name = parts[1] if len(parts) > 1 else "sha256"
            rounds = int(parts[2]) if len(parts) > 2 else 600000
            actual = hashlib.pbkdf2_hmac(name, password.encode(), salt.encode(), rounds)
        else:
            return False
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual.hex(), digest)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SecretBox:
    """Encrypts notification credentials and proxy addresses with a key kept in the data directory."""

    def __init__(self, key_path: Path):
        self._fernet = Fernet(_load_or_create(key_path))

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode()).decode()
        except InvalidToken:
            raise ConfigError("无法解密已保存的密钥：secret.key 可能被替换") from None


def _load_or_create(path: Path) -> bytes:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    return key
