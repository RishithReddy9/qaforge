"""Authenticator-app codes (RFC 6238 TOTP: SHA-1, 6 digits, 30 seconds), recovery codes and the QR image."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from typing import Optional
from urllib.parse import quote

STEP = 30


def new_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def verify(secret: str, code: str, last_step: int = 0, window: int = 1, now: Optional[float] = None) -> Optional[int]:
    """Return the time step the code belongs to, or None. A step that was already used (<= last_step) is refused."""
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6:
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for s in range(current - window, current + window + 1):
        if s > last_step and hmac.compare_digest(code_at(secret, s), code):
            return s
    return None


def otpauth_uri(secret: str, username: str, issuer: str = "QAForge") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(username)}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period={STEP}"


def qr_svg(uri: str) -> Optional[str]:
    """Inline SVG of the QR code, or None if the optional 'segno' package is missing (the manual key still works)."""
    try:
        import segno
        return segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#1b2540", light="#ffffff")
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------- recovery codes
def new_recovery_codes(n: int = 10) -> list[str]:
    out = []
    for _ in range(n):
        h = secrets.token_hex(8)
        out.append("-".join(h[i:i + 4] for i in range(0, 16, 4)))
    return out


def _norm(code: str) -> str:
    return "".join(ch for ch in (code or "").lower() if ch in "0123456789abcdef")


def hash_recovery(code: str) -> str:
    return hashlib.sha256(_norm(code).encode()).hexdigest()


def looks_like_recovery(code: str) -> bool:
    return len(_norm(code)) == 16
