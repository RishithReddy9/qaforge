"""Money rules. CRITICAL MODULE: every rupee shown to a customer is computed here."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.config import COUPONS, TAX_RATE


def money(value) -> Decimal:
    """Round to 2 decimals, half up (0.005 -> 0.01)."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def line_total(price: str, qty: int) -> Decimal:
    return money(Decimal(price) * qty)


def discount_for(subtotal: Decimal, code: str | None) -> Decimal:
    """Discount in rupees for a coupon code. Unknown or empty code gives 0. Never more than the subtotal."""
    c = COUPONS.get((code or "").upper())
    if not c:
        return Decimal("0.00")
    if c["type"] == "percent":
        d = money(subtotal * Decimal(c["value"]) / 100)
    else:
        d = money(c["value"])
    return min(d, subtotal)


def cart_totals(lines: list[dict], code: str | None = None) -> dict:
    subtotal = sum((line_total(l["price"], l["qty"]) for l in lines), Decimal("0.00"))
    discount = discount_for(subtotal, code)
    taxable = subtotal - discount
    tax = money(taxable * Decimal(TAX_RATE))
    total = taxable + tax
    return {"subtotal": str(subtotal), "discount": str(discount), "tax": str(tax), "total": str(total)}
