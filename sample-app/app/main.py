"""ShopPay sample app — the application under test for the QAForge demo.

Run: python -m uvicorn app.main:app --port 8100   (from sample-app/)"""
from __future__ import annotations

import copy

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from app.refunds import RefundError, apply_refund, remaining_balance
from app.templates import PAGE

SEED_ORDERS = {
    "ORD-1001": {"customer": "Asha V.", "amount": 1000.00, "paid_by": "card", "status": "Partially refunded", "refunded": 400.00, "refund_count": 1, "chargeback": "none"},
    "ORD-1002": {"customer": "Rahul N.", "amount": 800.00, "paid_by": "upi", "status": "Paid", "refunded": 0.0, "refund_count": 0, "chargeback": "open"},
    "ORD-1003": {"customer": "Meera I.", "amount": 450.00, "paid_by": "card", "status": "Cancelled", "refunded": 0.0, "refund_count": 0, "chargeback": "none"},
    "ORD-1004": {"customer": "Karan S.", "amount": 600.00, "paid_by": "card", "status": "Paid", "refunded": 0.0, "refund_count": 0, "chargeback": "none"},
    "ORD-1005": {"customer": "Divya R.", "amount": 300.00, "paid_by": "upi", "status": "Pending capture", "refunded": 0.0, "refund_count": 0, "chargeback": "none"},
    "ORD-1006": {"customer": "Vikram D.", "amount": 500.00, "paid_by": "card", "status": "Partially refunded", "refunded": 30.0, "refund_count": 3, "chargeback": "none"},
}
ORDERS = copy.deepcopy(SEED_ORDERS)
IDEMPOTENCY: dict[str, dict] = {}

app = FastAPI(title="ShopPay (sample app under test)")


class RefundIn(BaseModel):
    amount: str
    reason: str = ""


@app.get("/")
def index():
    return RedirectResponse("/orders/ORD-1001")


@app.get("/orders/{order_id}", response_class=HTMLResponse)
def order_page(order_id: str):
    o = ORDERS.get(order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return PAGE.format(order_id=order_id, balance=float(remaining_balance(o)), **o)


@app.get("/api/orders/{order_id}")
def get_order(order_id: str):
    o = ORDERS.get(order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return {"order_id": order_id, **o, "balance": float(remaining_balance(o))}


@app.post("/api/orders/{order_id}/refunds", status_code=201)
def create_refund(order_id: str, body: RefundIn, x_user_role: str = Header("viewer"),
                  idempotency_key: str | None = Header(None)):
    if idempotency_key and idempotency_key in IDEMPOTENCY:
        return IDEMPOTENCY[idempotency_key]
    o = ORDERS.get(order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    try:
        res = apply_refund(o, body.amount, x_user_role)
    except RefundError as e:
        raise HTTPException(e.status, str(e))
    if idempotency_key:
        IDEMPOTENCY[idempotency_key] = res
    return res


@app.post("/api/test/reset")
def reset():
    """Test hook: restore seed data."""
    ORDERS.clear()
    ORDERS.update(copy.deepcopy(SEED_ORDERS))
    IDEMPOTENCY.clear()
    return {"ok": True}
