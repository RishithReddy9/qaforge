"""Hand-written UI tests for CartCraft (Playwright). Run:  python -m pytest tests --browser chromium"""
from playwright.sync_api import Page, expect

from tests.pages.cart_page import CartPage

RUPEE = "₹"


def test_add_item_updates_total(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-100")
    expect(p.subtotal).to_have_text(f"{RUPEE}249.99")


def test_quantity_limit(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    for _ in range(10):
        p.add("P-100")
    p.add("P-100")
    expect(p.message).to_contain_text("Maximum 10 per item")


def test_coupon_percent_applied(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-300")
    p.apply_coupon_with_enter("SAVE10")
    expect(p.discount).to_have_text(f"{RUPEE}129.90")


def test_coupon_not_above_total(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-200")
    p.apply_coupon_with_enter("FLAT300")
    expect(p.total).to_have_text(f"{RUPEE}0.00")


def test_total_rounds_half_up(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-100")
    expect(p.total).to_have_text(f"{RUPEE}294.99")


def test_apply_coupon_button(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-100")
    p.click_apply_coupon("FLAT50")
    expect(p.message).to_contain_text("Coupon FLAT50 applied")


def test_checkout_places_order(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-200")
    p.place_order()
    expect(p.message).to_contain_text("ORD-0001 placed")


def test_shipping_quote_standard(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.get_quote("560001")
    expect(p.shipping_result).to_have_text(f"Delivery in 4 days, fee {RUPEE}59.00")
