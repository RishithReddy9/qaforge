"""State of the Jira and CI doubles: JSON files copied from seed/ into the data folder of the test or eval run."""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SEED_DIR = ROOT / "seed"
STATE_DIR = Path(os.getenv("QAFORGE_DATA_DIR", ROOT / "data")) / "doubles"
_lock = threading.Lock()


def state_path(name: str) -> Path:
    return STATE_DIR / f"{name}.json"


def load_state(name: str) -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path(name)
    if not p.exists():
        shutil.copy(SEED_DIR / f"{name}.json", p)
    with _lock:
        return json.loads(p.read_text(encoding="utf-8"))


def save_state(name: str, data: dict) -> None:
    with _lock:
        tmp = state_path(name).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(state_path(name))


def contains(hay: str, needle: str) -> bool:
    words = [w for w in needle.lower().split() if len(w) > 2]
    h = hay.lower()
    return all(w in h for w in words) if words else True
