"""Page object for the CartCraft page. Locators live here, so a broken locator is fixed in ONE place."""
from playwright.sync_api import Page


class CartPage:
    def __init__(self, page: Page, base_url: str):
        self.page = page
        self.base_url = base_url

    # ---- elements ---------------------------------------------------------------------------
    def _t(self, testid: str):
        return self.page.locator(f"[data-testid='{testid}']")

    @property
    def subtotal(self):
        return self._t("subtotal")

    @property
    def discount(self):
        return self._t("discount")

    @property
    def total(self):
        return self._t("total")

    @property
    def message(self):
        return self._t("message")

    @property
    def shipping_result(self):
        return self._t("shipping-result")

    # ---- actions ----------------------------------------------------------------------------
    def _version(self) -> int:
        return int(self.page.evaluate("Number(document.body.dataset.v || 0)"))

    def _settled(self, before: int) -> None:
        """Wait until the page has finished the request it just made (the page bumps data-v after every render)."""
        self.page.wait_for_function(f"Number(document.body.dataset.v || 0) > {before}")

    def open(self) -> "CartPage":
        self.page.goto(f"{self.base_url}/")
        self.page.wait_for_function("document.body.dataset.v !== undefined")
        return self

    def add(self, product_id: str) -> None:
        v = self._version()
        self._t(f"add-{product_id}").click()
        self._settled(v)

    def apply_coupon_with_enter(self, code: str) -> None:
        v = self._version()
        self.page.fill("#coupon-code", code)
        self.page.press("#coupon-code", "Enter")
        self._settled(v)

    def click_apply_coupon(self, code: str) -> None:
        """Type a coupon and press the Apply button."""
        v = self._version()
        self.page.fill("#coupon-code", code)
        self.page.click('#apply-coupon-btn')
        self._settled(v)

    def place_order(self) -> None:
        v = self._version()
        self._t("place-order").click()
        self._settled(v)

    def get_quote(self, pin: str) -> None:
        v = self._version()
        self.page.fill("#pin", pin)
        self._t("quote").click()
        self._settled(v)
