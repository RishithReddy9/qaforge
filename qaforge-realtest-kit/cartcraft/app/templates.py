"""The single page of CartCraft (plain HTML + a little JavaScript, no template engine)."""

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>CartCraft</title>
<style>
body{font-family:system-ui;margin:32px;color:#1b2540;max-width:760px}
.panel{border:1px solid #d9dce3;border-radius:8px;padding:16px;margin:16px 0}
.btn{background:#3d4fb8;color:#fff;border:0;padding:6px 12px;border-radius:6px;cursor:pointer}
table{width:100%;border-collapse:collapse} td,th{padding:4px 8px;text-align:left}
#message{min-height:1.4em;color:#8a2b0b}
</style></head>
<body>
<h1 id="title" data-testid="page-title">CartCraft</h1>

<div class="panel" id="products" data-testid="products"></div>

<div class="panel">
  <h2>Your cart</h2>
  <table><tbody id="cart-lines" data-testid="cart-lines"></tbody></table>
  <p>Subtotal: <strong id="subtotal" data-testid="subtotal">&#8377;0.00</strong></p>
  <p>Discount: <strong id="discount" data-testid="discount">&#8377;0.00</strong></p>
  <p>Tax: <strong id="tax" data-testid="tax">&#8377;0.00</strong></p>
  <p>Total: <strong id="total" data-testid="total">&#8377;0.00</strong></p>
  <form id="coupon-form" onsubmit="return applyCoupon(event)">
    <label for="coupon-code">Coupon</label>
    <input id="coupon-code" name="coupon" type="text" data-testid="coupon-input"/>
    <button id="apply-coupon-btn" class="btn" type="button" onclick="applyCoupon(event)">Apply</button>
  </form>
  <p><button id="place-order-btn" data-testid="place-order" class="btn" type="button" onclick="placeOrder()">Place order</button></p>
  <div id="message" role="status" data-testid="message"></div>
</div>

<div class="panel">
  <label for="pin">PIN code</label>
  <input id="pin" type="text" data-testid="pin-input"/>
  <button id="quote-btn" data-testid="quote" class="btn" type="button" onclick="getQuote()">Get delivery quote</button>
  <div id="shipping-result" data-testid="shipping-result"></div>
</div>

<script>
const inr = (x) => '\\u20B9' + Number(x).toFixed(2);
const bump = () => { document.body.dataset.v = String(Number(document.body.dataset.v || 0) + 1); };
async function api(path, opts) {
  const r = await fetch(path, opts);
  let data = {}; try { data = await r.json(); } catch (e) {}
  return {ok: r.ok, data};
}
async function loadProducts() {
  const r = await api('/api/products');
  document.getElementById('products').innerHTML = r.data.products.map(p =>
    `<div>${p.name} &#8212; ${inr(p.price)} <button class="btn" id="add-${p.id}" data-testid="add-${p.id}" onclick="addItem('${p.id}')">Add to cart</button></div>`).join('');
}
function render(c) {
  document.getElementById('cart-lines').innerHTML = c.lines.map(l =>
    `<tr><td>${l.name}</td><td>x ${l.qty}</td><td>${inr(l.price)}</td></tr>`).join('');
  for (const k of ['subtotal', 'discount', 'tax', 'total']) document.getElementById(k).textContent = inr(c[k]);
  bump();
}
async function refresh() { render((await api('/api/cart')).data); }
async function addItem(id) {
  const r = await api('/api/cart/items', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({product_id: id, qty: 1})});
  document.getElementById('message').textContent = r.ok ? 'Added ' + id : r.data.detail;
  await refresh();
}
async function applyCoupon(e) {
  if (e) e.preventDefault();
  const code = document.getElementById('coupon-code').value;
  const r = await api('/api/cart/coupon', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({code})});
  document.getElementById('message').textContent = r.ok ? 'Coupon ' + code.toUpperCase() + ' applied' : r.data.detail;
  await refresh();
  return false;
}
async function placeOrder() {
  const r = await api('/api/orders', {method: 'POST'});
  document.getElementById('message').textContent = r.ok ? 'Order ' + r.data.order_id + ' placed' : r.data.detail;
  await refresh();
}
async function getQuote() {
  const pin = document.getElementById('pin').value;
  const r = await api('/api/shipping-quote?pin=' + encodeURIComponent(pin));
  document.getElementById('shipping-result').textContent = r.ok
    ? 'Delivery in ' + r.data.days + ' days, fee ' + inr(r.data.fee) : r.data.detail;
  bump();
}
loadProducts().then(refresh);
</script></body></html>"""
