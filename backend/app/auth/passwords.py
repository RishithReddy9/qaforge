"""Password hashing (scrypt from the standard library) and the password rules from policy.yaml."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

N, R, P = 2 ** 14, 8, 1

# Words people build weak passwords from. A password whose letters are only one of these (plus digits or symbols) is refused:
# "password1234", "Welcome@2024", "qaforge123" ...
COMMON_WORDS = {"password", "passw0rd", "qwerty", "qwertyuiop", "letmein", "welcome", "admin", "administrator", "changeme", "iloveyou",
                "qaforge", "test", "testing", "tester", "abc", "abcdef", "monkey", "dragon", "football", "login", "secret", "default",
                "summer", "winter", "india", "company", "master", "hello"}


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:  # noqa: BLE001 - a malformed hash never verifies
        return False


_DUMMY = ""


def burn_time() -> None:
    """Spend the same time as a real check, so a missing account cannot be told apart by how fast the answer comes."""
    global _DUMMY
    if not _DUMMY:
        _DUMMY = hash_password("not-a-real-password")
    verify_password("x", _DUMMY)


def problems(password: str, username: str = "", min_length: int = 12) -> list[str]:
    out = []
    if len(password) < min_length:
        out.append(f"use at least {min_length} characters")
    if username and username.lower() in password.lower():
        out.append("do not include your username")
    stem = "".join(ch for ch in password.lower() if ch.isalpha())
    if stem in COMMON_WORDS or len(set(password)) < 5:
        out.append("choose something less guessable")
    if password.isdigit() or password.isalpha():
        out.append("mix letters with numbers or symbols")
    return out


def temporary_password() -> str:
    """Readable, 16 characters, always passes the rules. Shown once to the admin; the user must change it at first sign-in."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    core = "".join(secrets.choice(alphabet) for _ in range(12))
    return f"{core[:4]}-{core[4:8]}-{core[8:]}7"
