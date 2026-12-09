"""CartCraft: a tiny shopping-cart app used as the application under test.

Run:  python -m uvicorn app.main:app --port 8200
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app import cart, orders, shipping
from app.catalog import PRODUCTS
from app.templates import PAGE

app = FastAPI(title="CartCraft (application under test)")


class ItemIn(BaseModel):
    product_id: str
    qty: int = 1


class CouponIn(BaseModel):
    code: str


def _version() -> str:
    f = Path(__file__).parent / "version.txt"          # written by the deploy workflow
    return f.read_text().strip()[:7] if f.exists() else os.getenv("APP_VERSION", "dev")


@app.get("/", response_class=HTMLResponse)
def index():
    return PAGE


@app.get("/health")
def health():
    return {"status": "ok", "version": _version()}


@app.get("/api/products")
def products():
    return {"products": [{"id": k, **v} for k, v in PRODUCTS.items()]}


@app.get("/api/cart")
def get_cart():
    return cart.view()


@app.post("/api/cart/items", status_code=201)
def add_item(body: ItemIn):
    try:
        cart.add_item(body.product_id, body.qty)
    except cart.CartError as e:
        raise HTTPException(e.status, str(e))
    return cart.view()


@app.post("/api/cart/coupon")
def apply_coupon(body: CouponIn):
    try:
        cart.apply_coupon(body.code)
    except cart.CartError as e:
        raise HTTPException(e.status, str(e))
    return cart.view()


@app.post("/api/orders", status_code=201)
def place_order():
    try:
        return orders.place_order()
    except cart.CartError as e:
        raise HTTPException(e.status, str(e))


@app.get("/api/shipping-quote")
def shipping_quote(pin: str):
    try:
        return shipping.quote(pin, cart.view()["subtotal"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    except shipping.ShippingUnavailable as e:
        raise HTTPException(502, str(e))


@app.post("/api/test/reset")
def reset():
    """Test hook: empty the cart and restart order numbers."""
    cart.reset()
    orders.reset()
    return {"ok": True}
