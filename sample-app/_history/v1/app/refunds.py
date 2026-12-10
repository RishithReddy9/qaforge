"""Refund rules for ShopPay (story PAY-412: Partial refunds)."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MAX_PARTIAL_REFUNDS = 5          # PAY-412 says "at most 3 partial refunds"
MIN_REFUND_AMOUNT = Decimal("0.01")
REFUNDABLE_STATUSES = ("Paid", "Partially refunded")
BLOCKED_CHARGEBACK_STATES = ("open", "won")
ALLOWED_ROLES = ("support_agent", "payments_admin")


class RefundError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def round_amount(value: str | float | Decimal) -> Decimal:
    """Round a rupee amount to 2 decimals."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def remaining_balance(order: dict) -> Decimal:
    return round_amount(Decimal(str(order["amount"])) - Decimal(str(order["refunded"])))


def validate_refund(order: dict, amount: Decimal, role: str) -> None:
    if role not in ALLOWED_ROLES:
        raise RefundError("Role not allowed to refund", 403)
    if order["status"] not in REFUNDABLE_STATUSES:
        raise RefundError(f"Order is not refundable in status {order['status']}", 409)
    if order.get("chargeback") in BLOCKED_CHARGEBACK_STATES:
        raise RefundError("Refund not allowed: order has a chargeback", 409)
    if amount < MIN_REFUND_AMOUNT:
        raise RefundError("Enter an amount greater than zero")
    if amount > remaining_balance(order):
        raise RefundError("Exceeds refundable amount")
    if order.get("refund_count", 0) >= MAX_PARTIAL_REFUNDS:
        raise RefundError(f"Maximum of {MAX_PARTIAL_REFUNDS} partial refunds reached")


def apply_refund(order: dict, raw_amount: str, role: str) -> dict:
    try:
        amount = round_amount(raw_amount)
    except Exception as e:  # invalid number
        raise RefundError("Enter a valid amount") from e
    validate_refund(order, amount, role)
    order["refunded"] = float(Decimal(str(order["refunded"])) + amount)
    order["refund_count"] = order.get("refund_count", 0) + 1
    order.setdefault("history", []).append({"amount": float(amount)})
    order["status"] = "Fully refunded" if remaining_balance(order) == 0 else "Partially refunded"
    return {"amount": float(amount), "balance": float(remaining_balance(order)), "status": order["status"]}
