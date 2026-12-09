"""Delivery quote. In production a courier service answers; set SHIPPING_URL to call it.
Without SHIPPING_URL a built-in table is used (this is what CI and local runs do)."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from app.config import FREE_SHIPPING_FROM

RATES = json.loads((Path(__file__).parent / "data" / "shipping_rates.json").read_text(encoding="utf-8"))


class ShippingUnavailable(Exception):
    pass


def quote(pin: str, subtotal: str) -> dict:
    if not (pin.isdigit() and len(pin) == 6):
        raise ValueError("Enter a 6 digit PIN code")
    url = os.getenv("SHIPPING_URL", "")
    if url:
        try:
            with urllib.request.urlopen(f"{url.rstrip('/')}/quote?pin={pin}", timeout=3) as r:       # noqa: S310
                data = json.loads(r.read().decode())
        except Exception as e:                                                                   # noqa: BLE001
            raise ShippingUnavailable(f"Shipping service unavailable ({type(e).__name__}: {e})") from e
        return {"fee": data["fee"], "days": data["days"]}
    zone = RATES["zones"].get(pin[0], RATES["default"])
    fee = "0.00" if float(subtotal) >= float(FREE_SHIPPING_FROM) else zone["fee"]
    return {"fee": fee, "days": zone["days"]}
