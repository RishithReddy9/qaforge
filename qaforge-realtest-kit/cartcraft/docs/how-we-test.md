# How we test CartCraft

* UI tests use Playwright with a page object (`tests/pages/cart_page.py`). Locators live only in the page object.
* Prefer `data-testid` locators. Plain ids are allowed for old code but break when the page is redesigned.
* Every UI test starts from an empty cart (`/api/test/reset`).
* Flaky tests are quarantined by QAForge in `quarantine.json`; fix them within one sprint.
* A pull request needs a green `gate` check before it can be merged into `main`.
