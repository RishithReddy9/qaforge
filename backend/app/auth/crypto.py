"""Encrypts MFA secrets at rest (Fernet). The key comes from QAFORGE_SECRET_KEY, or is created once in the data folder."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
from functools import lru_cache
from threading import Lock

_key_lock = Lock()

class CryptoUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _fernet():
    from app.core.config import settings

    try:
        from cryptography.fernet import Fernet
    except ImportError as e:  # pragma: no cover
        raise CryptoUnavailable("MFA needs the 'cryptography' package: pip install cryptography") from e
    raw = settings.secret_key
    if not raw:
        f = settings.data_dir / "secret.key"
        with _key_lock:
            if not f.exists():
                with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as key_file:
                    key_file.write(secrets.token_urlsafe(48))
            raw = f.read_text(encoding="utf-8").strip()
        if not raw:
            raise CryptoUnavailable("The local encryption key is empty")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()
