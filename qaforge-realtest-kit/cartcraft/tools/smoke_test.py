"""Post-deploy smoke test: the live site answers, runs the commit we just deployed, and does the money maths right."""
import json
import os
import sys
import time
import urllib.request

SITE = os.environ["SITE_URL"].rstrip("/")
EXPECT = os.environ.get("EXPECT_SHA", "")[:7]


def call(path, method="GET", body=None):
    req = urllib.request.Request(SITE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:       # noqa: S310
        return json.loads(r.read().decode())


def wait_for_health(minutes=6):
    end = time.time() + minutes * 60
    last = ""
    while time.time() < end:
        try:
            h = call("/health")
            if h.get("status") == "ok" and (not EXPECT or h.get("version") == EXPECT):
                return h
            last = f"answered but version is {h.get('version')} (want {EXPECT})"
        except Exception as e:                               # noqa: BLE001  (free tier cold start takes minutes)
            last = str(e)
        time.sleep(10)
    sys.exit(f"SMOKE FAIL: site not healthy on the expected version: {last}")


def main():
    h = wait_for_health()
    print("health ok:", h)
    call("/api/test/reset", "POST")
    call("/api/cart/items", "POST", {"product_id": "P-100", "qty": 1})
    cart = call("/api/cart")
    if cart["total"] != "294.99":
        sys.exit(f"SMOKE FAIL: total for one Notebook is {cart['total']}, expected 294.99")
    call("/api/test/reset", "POST")
    print("smoke test passed")


main()
