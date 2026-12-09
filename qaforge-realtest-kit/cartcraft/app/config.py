"""Business constants for CartCraft. Shared by pricing, cart and shipping."""
MAX_QTY = 10                      # most units of one product in a cart
TAX_RATE = "0.18"                 # 18% GST on the discounted subtotal (string: used with Decimal)
FREE_SHIPPING_FROM = "500.00"     # subtotal at or above this ships free
COUPONS = {
    "SAVE10": {"type": "percent", "value": "10"},    # 10% off the subtotal
    "FLAT50": {"type": "flat", "value": "50"},       # Rs 50 off
    "FLAT300": {"type": "flat", "value": "300"},     # Rs 300 off (never more than the subtotal)
}
