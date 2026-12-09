# CartCraft pricing rules

1. Subtotal is the sum of price x quantity for every line, each line rounded to 2 decimals, half up.
2. A coupon takes money off the subtotal. `SAVE10` is 10% off. `FLAT50` is Rs 50 off. `FLAT300` is Rs 300 off.
3. A discount can never be more than the subtotal, so the total never goes below zero.
4. Tax is 18% of the discounted subtotal, rounded half up to 2 decimals (0.005 rounds to 0.01).
5. Total is the discounted subtotal plus tax.
6. Only one coupon is active at a time. The newest one replaces the older one.
7. At most 10 units of one product per cart.
