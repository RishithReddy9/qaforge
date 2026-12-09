"""Cart state (one global cart, enough for a demo) and its rules."""
from __future__ import annotations

from app.catalog import get_product
from app.config import COUPONS, MAX_QTY
from app.pricing import cart_totals

_STATE: dict = {"items": {}, "coupon": None}


class CartError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def reset() -> None:
    _STATE["items"].clear()
    _STATE["coupon"] = None


def add_item(product_id: str, qty: int = 1) -> None:
    p = get_product(product_id)
    if not p:
        raise CartError("Unknown product", 404)
    new_qty = _STATE["items"].get(product_id, 0) + qty
    if qty < 1:
        raise CartError("Quantity must be at least 1")
    if new_qty > MAX_QTY:
        raise CartError(f"Maximum {MAX_QTY} per item")
    _STATE["items"][product_id] = new_qty


def apply_coupon(code: str) -> None:
    if code.upper() not in COUPONS:
        raise CartError("Invalid coupon")
    _STATE["coupon"] = code.upper()


def view() -> dict:
    lines = []
    for pid, qty in _STATE["items"].items():
        p = get_product(pid)
        lines.append({"id": pid, "name": p["name"], "price": p["price"], "qty": qty})
    return {"lines": lines, "coupon": _STATE["coupon"], **cart_totals(lines, _STATE["coupon"])}
