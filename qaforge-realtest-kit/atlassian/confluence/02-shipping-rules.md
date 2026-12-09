Delivery rules for CartCraft

* Delivery needs a 6 digit PIN code. Anything else shows "Enter a 6 digit PIN code".
* Fee and days depend on the first digit of the PIN. PIN codes starting with 5 cost Rs 59 and take 4 days.
* A subtotal of Rs 500 or more ships free.
* A courier service may be configured. If it does not answer, the page shows "Shipping service unavailable" (HTTP 502). That is an environment
  problem, not a product defect: report it to DevOps.
