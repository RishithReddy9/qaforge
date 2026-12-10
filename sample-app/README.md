# ShopPay — sample application under test

A tiny refund web app used by the QAForge demo. It deliberately contains:
- a **rounding regression** (`round_amount` truncates instead of rounding half-up; see BUG-305),
- a **changed button id** (`#refund-btn` → `#submit-refund-btn`) that breaks the page object,
- a **story/code mismatch** (`MAX_PARTIAL_REFUNDS = 5`, story PAY-412 says 3).

Run: `python -m uvicorn app.main:app --port 8100` then open http://localhost:8100
UI tests (optional): `pip install pytest-playwright requests && playwright install chromium && pytest`
