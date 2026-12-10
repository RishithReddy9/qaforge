"""Smoke test for a deployed QAForge. Standard library only. Usage: python scripts/ci/smoke_test.py https://host [--wait 300]

Checks, with normal TLS verification (never disabled):
  1. /api/auth/status answers 200 with JSON           (the API is up)
  2. /                answers 200 with HTML           (the web app is up behind the proxy)
  3. /api/stories     answers 401 without a session   (sign-in is enforced: a deployment that is open to anyone fails)
  4. port 8000 is not reachable from outside          (only the proxy is published)
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def fetch(url: str) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "qaforge-smoke"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def checks(base: str) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []
    code, body = fetch(base + "/api/auth/status")
    try:
        json.loads(body)
        ok_json = True
    except ValueError:
        ok_json = False
    out.append(("API answers /api/auth/status", code == 200 and ok_json, f"HTTP {code}"))
    code, body = fetch(base + "/")
    out.append(("web app answers /", code == 200 and "<html" in body.lower(), f"HTTP {code}"))
    code, _ = fetch(base + "/api/stories")
    out.append(("sign-in is enforced (/api/stories -> 401)", code == 401, f"HTTP {code}"))
    host = urllib.parse.urlparse(base).hostname or ""
    try:
        socket.create_connection((host, 8000), timeout=4).close()
        out.append(("API port 8000 is closed to the outside", False, "port 8000 accepted a connection"))
    except OSError:
        out.append(("API port 8000 is closed to the outside", True, "not reachable"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--wait", type=int, default=300, help="seconds to keep retrying while the new version starts")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    if not base.startswith("https://"):
        print("refusing to smoke-test a non-HTTPS address")
        return 2
    deadline, res = time.time() + a.wait, []
    while True:
        try:
            res = checks(base)
        except Exception as e:  # noqa: BLE001  DNS/TLS/connect errors while the stack restarts
            res = [("reach the site", False, f"{type(e).__name__}: {e}")]
        if all(ok for _, ok, _ in res) or time.time() > deadline:
            break
        time.sleep(10)
    for name, ok, note in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({note})")
    return 0 if all(ok for _, ok, _ in res) else 1


if __name__ == "__main__":
    sys.exit(main())
