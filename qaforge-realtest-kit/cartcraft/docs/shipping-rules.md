# CartCraft delivery rules

* Delivery needs a 6 digit PIN code. Anything else shows "Enter a 6 digit PIN code".
* Fee and days depend on the first digit of the PIN (zone table in `app/data/shipping_rates.json`).
* A subtotal of Rs 500 or more ships free.
* If a courier service address is configured (`SHIPPING_URL`), it is asked first. When it does not answer, the page shows
  "Shipping service unavailable" and the API returns HTTP 502.
