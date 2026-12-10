"""HTML for the refund screen (kept inline so the sample app has no template dependency)."""

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>ShopPay · Order {order_id}</title>
<style>body{{font-family:system-ui;margin:40px;color:#1b2540}} .refund-panel{{border:1px solid #d9dce3;padding:16px;border-radius:8px;max-width:420px}}
.btn{{background:#3d4fb8;color:#fff;border:0;padding:8px 14px;border-radius:6px;cursor:pointer}}</style></head>
<body>
<h1>Order {order_id}</h1>
<p>Customer: {customer} · Paid ₹{amount:.2f} by {paid_by}</p>
<p>Status: <strong id="status" data-testid="order-status">{status}</strong></p>
<p>Refundable balance: <strong id="balance" data-testid="balance">₹{balance:.2f}</strong></p>
<form id="refund-form" class="refund-panel" onsubmit="return submitRefund(event)">
  <label for="amount">Refund amount</label>
  <input id="amount" name="amount" type="text" data-testid="refund-amount"/>
  <button id="submit-refund-btn" data-testid="submit-refund" class="btn btn-primary" type="submit">Submit refund</button>
  <div id="message" role="status" data-testid="refund-message"></div>
</form>
<script>
async function submitRefund(e) {{
  e.preventDefault();
  const amount = document.getElementById('amount').value;
  const r = await fetch('/api/orders/{order_id}/refunds', {{method: 'POST',
      headers: {{'Content-Type': 'application/json', 'X-User-Role': 'support_agent'}},
      body: JSON.stringify({{amount}})}});
  const data = await r.json();
  const msg = document.getElementById('message');
  if (r.ok) {{
    msg.textContent = 'Refund of ₹' + data.amount.toFixed(2) + ' initiated';
    document.getElementById('balance').textContent = '₹' + data.balance.toFixed(2);
    document.getElementById('status').textContent = data.status;
  }} else {{ msg.textContent = data.detail; }}
  return false;
}}
</script></body></html>"""
