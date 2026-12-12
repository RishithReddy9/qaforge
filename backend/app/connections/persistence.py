"""Atomic connector settings storage with an encrypted representation for tokens."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from app.auth.crypto import decrypt, encrypt

SECRET_KEYS = frozenset({"ATLASSIAN_API_TOKEN", "GITHUB_ACTIONS_TOKEN"})
CONNECTION_ENV_KEYS = SECRET_KEYS | {"ATLASSIAN_SITE_URL", "ATLASSIAN_EMAIL"}
LOCK = RLock()


class ConnectionStoreError(RuntimeError):
    pass


def read(path: Path, *, migrate: bool = False) -> dict[str, str]:
    with LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("invalid settings format")
            if "version" in data:
                if data["version"] != 1 or not isinstance(data.get("values"), dict):
                    raise ValueError("unsupported settings format")
                return {key: decrypt(value) if key in SECRET_KEYS and value else value
                        for key, value in data["values"].items() if isinstance(value, str)}
            values = {key: value for key, value in data.items() if isinstance(value, str)}
            if migrate:
                write(path, values)
            return values
        except ConnectionStoreError:
            raise
        except Exception:
            raise ConnectionStoreError("Saved connections could not be loaded. Check the data file and encryption key.") from None


def write(path: Path, values: dict[str, str]) -> None:
    with LOCK:
        tmp = None
        try:
            protected = {key: encrypt(value) if key in SECRET_KEYS and value else value for key, value in values.items()}
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".connections-", delete=False) as f:
                tmp = Path(f.name)
                json.dump({"version": 1, "values": protected}, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except Exception:
            raise ConnectionStoreError("Saved connections could not be encrypted or written.") from None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
