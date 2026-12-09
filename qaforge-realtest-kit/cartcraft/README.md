# CartCraft

A very small shopping-cart web app (FastAPI + one HTML page) used as the **application under test** for QAForge.

* Products, a cart, coupons (`SAVE10`, `FLAT50`, `FLAT300`), 18% tax, checkout, and a delivery quote by PIN code.
* Run it: `pip install -r requirements.txt` then `python -m uvicorn app.main:app --port 8200`, open http://localhost:8200
* Test it: `pip install -r requirements-dev.txt`, `python -m playwright install chromium`, then `python -m pytest tests --browser chromium`
* Module map for QAForge: `qaforge_map.yaml`. Rules in `docs/`.

## Layout
| Path | What |
|---|---|
| `app/pricing.py` | money rules (critical: every price comes from here) |
| `app/cart.py`, `app/catalog.py`, `app/config.py` | cart state, products, constants |
| `app/orders.py` | checkout |
| `app/shipping.py` | delivery quote (calls a courier service when `SHIPPING_URL` is set) |
| `app/templates.py`, `app/main.py` | the page and the API |
| `tests/` | Playwright UI tests and the page object |
| `.github/workflows/` | `ui-tests`, `release-gate`, `deploy` |
