"""Checkout: turns the current cart into an order number and empties the cart."""
from __future__ import annotations

from app import cart

_COUNTER = {"n": 0}


def reset() -> None:
    _COUNTER["n"] = 0


def place_order() -> dict:
    snap = cart.view()
    if not snap["lines"]:
        raise cart.CartError("Cart is empty")
    _COUNTER["n"] += 1
    order_id = f"ORD-{_COUNTER['n']:04d}"
    cart.reset()
    return {"order_id": order_id, "total": snap["total"]}
