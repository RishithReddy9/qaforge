"""Encrypts MFA secrets at rest (Fernet). The key comes from QAFORGE_SECRET_KEY, or is created once in the data folder."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
from functools import lru_cache

from app.core.config import settings


class CryptoUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError as e:  # pragma: no cover
        raise CryptoUnavailable("MFA needs the 'cryptography' package: pip install cryptography") from e
    raw = settings.secret_key
    if not raw:
        f = settings.data_dir / "secret.key"
        if not f.exists():
            f.write_text(secrets.token_urlsafe(48), encoding="utf-8")
            try:
                os.chmod(f, 0o600)
            except OSError:
                pass
        raw = f.read_text(encoding="utf-8").strip()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()
