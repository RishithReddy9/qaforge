"""Page object for the refund screen (used by hand-written and QAForge-generated tests)."""
from playwright.sync_api import Page


class RefundPage:
    def __init__(self, page: Page, base_url: str):
        self.page = page
        self.base_url = base_url

    def open(self, order_id: str) -> "RefundPage":
        self.page.goto(f"{self.base_url}/orders/{order_id}")
        return self

    @property
    def message(self):
        return self.page.locator("#message")

    def balance_text(self) -> str:
        return self.page.locator("#balance").inner_text()

    def status_text(self) -> str:
        return self.page.locator("#status").inner_text()

    def submit_refund(self, amount: str) -> None:
        """Submit with the keyboard (Enter) — used by the business-rule tests."""
        self.page.fill("#amount", str(amount))
        self.page.press("#amount", "Enter")
        self.page.wait_for_function("document.querySelector('#message').textContent.length > 0")

    def click_submit_button(self, amount: str) -> None:
        """Submit by clicking the 'Submit refund' button — used by the UI control test."""
        self.page.fill("#amount", str(amount))
        self.page.click('#refund-btn')
