"""Product catalogue (in memory, no database)."""
PRODUCTS = {
    "P-100": {"name": "Notebook", "price": "249.99"},
    "P-200": {"name": "Pen set", "price": "99.50"},
    "P-300": {"name": "Desk lamp", "price": "1299.00"},
}


def get_product(product_id: str) -> dict | None:
    p = PRODUCTS.get(product_id)
    return {"id": product_id, **p} if p else None
