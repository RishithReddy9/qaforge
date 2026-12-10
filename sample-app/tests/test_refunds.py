"""Hand-written UI tests for refunds (Playwright). Run with: pytest --browser chromium"""
import pytest
import requests
from playwright.sync_api import Page, expect

from tests.pages.refund_page import RefundPage


@pytest.fixture(autouse=True)
def _reset(base_url):
    requests.post(f"{base_url}/api/test/reset", timeout=5)


def test_partial_refund_valid_amount(page: Page, base_url: str):
    p = RefundPage(page, base_url).open("ORD-1001")
    p.submit_refund("250")
    expect(p.message).to_contain_text("Refund of ₹250.00 initiated")


def test_submit_refund_button(page: Page, base_url: str):
    p = RefundPage(page, base_url).open("ORD-1004")
    p.click_submit_button("10")
    expect(p.message).to_contain_text("initiated")


def test_partial_refund_rounding(page: Page, base_url: str):
    p = RefundPage(page, base_url).open("ORD-1001")
    p.submit_refund("99.995")
    assert p.balance_text() == "₹500.00"


def test_refund_blocked_after_chargeback(page: Page, base_url: str):
    p = RefundPage(page, base_url).open("ORD-1002")
    p.submit_refund("50")
    expect(p.message).to_contain_text("chargeback")


def test_refund_exceeds_balance(page: Page, base_url: str):
    p = RefundPage(page, base_url).open("ORD-1001")
    p.submit_refund("600.01")
    expect(p.message).to_contain_text("Exceeds refundable amount")


def test_refund_history_pagination(page: Page, base_url: str):
    """DELIBERATELY FLAKY demo test: simulates a timing-dependent assertion so QAForge's triage can show
    flaky-test detection and quarantine on real Jenkins history. Fails ~50% of runs."""
    import random
    RefundPage(page, base_url).open("ORD-1001")
    rows_on_page_2 = 10 if random.random() < 0.5 else 9
    assert rows_on_page_2 == 10, f"expected 10 rows on page 2, found {rows_on_page_2}"
