"use strict";

const storeState = {
  categories: [],
  products: [],
  cart: {items: [], total_quantity: 0, subtotal: {cents: 0, formatted: "€0.00"}},
  filters: {q: "", category: "", min_price: "", max_price: "", sort: "featured", semantic: false},
  quote: null,
  idempotencyKey: null,
  lastOrder: null,
  currentProduct: null,
};

const storeApp = document.querySelector("#app");
const authDialog = document.querySelector("#auth-dialog");

function storeVariantLabel(value) {
  if (value && typeof value === "object") return Object.values(value).join(" / ");
  try {
    return Object.values(JSON.parse(value)).join(" / ");
  } catch {
    return String(value || "Standard");
  }
}

function storeProductCard(product) {
  const stock = product.total_stock;
  const priceLabel = product.variants.length ? holoMoney(product.min_price_cents) : "Unavailable";
  const stockBadge = stock === 0 ? `<span class="badge danger">Out of stock</span>` : stock <= 5 ? `<span class="badge warning">Only ${stock} left</span>` : `<span class="badge">In stock</span>`;
  return `<article class="product-card">
    <a href="#/product/${product.id}" tabindex="-1" aria-hidden="true"><img src="${holoEscape(product.image_url)}" alt="" width="640" height="480"></a>
    <div class="product-card-body">
      <span class="badge neutral">${holoEscape(product.category.name)}</span>
      <h3><a href="#/product/${product.id}">${holoEscape(product.name)}</a></h3>
      <p>${holoEscape(product.description.slice(0, 115))}${product.description.length > 115 ? "…" : ""}</p>
      <div class="product-card-footer"><div><span class="price">${holoEscape(priceLabel)}</span><br>${stockBadge}</div><a class="button secondary small" href="#/product/${product.id}" aria-label="View ${holoEscape(product.name)}">View</a></div>
      ${product.semantic_score !== undefined ? `<small class="muted">Semantic score ${holoEscape(product.semantic_score)}</small>` : ""}
    </div>
  </article>`;
}

function storeUpdateCartCount() {
  document.querySelector("#cart-count").textContent = storeState.cart.total_quantity || 0;
}

async function storeRefreshCart() {
  if (!HoloSession.user) {
    storeState.cart = {items: [], total_quantity: 0, subtotal: {cents: 0, formatted: "€0.00"}};
  } else {
    storeState.cart = await holoApi("/api/cart");
  }
  storeUpdateCartCount();
}

async function storeLoadProducts() {
  const parameters = new URLSearchParams({page_size: "24", sort: storeState.filters.sort});
  for (const key of ["q", "category"]) if (storeState.filters[key]) parameters.set(key, storeState.filters[key]);
  if (storeState.filters.min_price !== "") parameters.set("min_price", String(Math.round(Number(storeState.filters.min_price) * 100)));
  if (storeState.filters.max_price !== "") parameters.set("max_price", String(Math.round(Number(storeState.filters.max_price) * 100)));
  if (storeState.filters.semantic && storeState.filters.q) parameters.set("semantic", "true");
  const data = await holoApi(`/api/products?${parameters}`);
  storeState.products = data.items;
  storeState.productMeta = data;
  if (data.query && data.provider !== "sqlite-keyword-v1" && HoloSession.user?.ai_consent && data.items[0]) {
    holoApi("/api/me/ai-events", {method: "POST", body: {product_id: data.items[0].id, event_type: "search"}}).catch(() => {});
  }
}

function storeFilters() {
  const categories = storeState.categories.map((category) => `<option value="${holoEscape(category.slug)}" ${storeState.filters.category === category.slug ? "selected" : ""}>${holoEscape(category.name)}</option>`).join("");
  return `<form id="filter-form" class="filter-panel" aria-label="Product filters"><div class="filter-grid">
    <label>Search<input type="search" name="q" value="${holoEscape(storeState.filters.q)}" placeholder="Try headphones or workspace" maxlength="100"></label>
    <label>Category<select name="category"><option value="">All categories</option>${categories}</select></label>
    <label>Min €<input type="number" name="min_price" min="0" step="0.01" value="${holoEscape(storeState.filters.min_price)}"></label>
    <label>Max €<input type="number" name="max_price" min="0" step="0.01" value="${holoEscape(storeState.filters.max_price)}"></label>
    <label>Sort<select name="sort"><option value="featured" ${storeState.filters.sort === "featured" ? "selected" : ""}>Featured</option><option value="price_asc" ${storeState.filters.sort === "price_asc" ? "selected" : ""}>Price: low first</option><option value="price_desc" ${storeState.filters.sort === "price_desc" ? "selected" : ""}>Price: high first</option><option value="name" ${storeState.filters.sort === "name" ? "selected" : ""}>Name</option></select></label>
    <button class="button primary" type="submit">Apply</button>
  </div><label class="check-label"><input type="checkbox" name="semantic" ${storeState.filters.semantic ? "checked" : ""}> Use semantic search <span class="muted small-text">offline deterministic fallback</span></label></form>`;
}

async function storeHome() {
  await storeLoadProducts();
  const products = storeState.products;
  storeApp.innerHTML = `<section class="hero"><div><p class="eyebrow">Thoughtful goods · synthetic catalog</p><h1>Better tools for everyday rituals.</h1><p>Explore a working self-hosted storefront with server-owned prices, resonant search and a checkout built for safe retries.</p><div class="button-row"><a class="button primary" href="#catalog">Browse the collection</a><a class="button secondary" href="#/account">Privacy controls</a></div></div><img class="hero-art" src="/assets/headphones.svg" alt="Abstract Aurora headphones illustration" width="640" height="480"></section>
    <section id="catalog" aria-labelledby="catalog-title"><div class="section-heading"><div><p class="eyebrow">The collection</p><h2 id="catalog-title">Find your next favorite</h2><p>${storeState.productMeta.total} synthetic products · ${holoEscape(storeState.productMeta.provider)}</p></div></div>
    ${storeFilters()}
    <div id="catalog-results" aria-live="polite">${products.length ? `<div class="product-grid">${products.map(storeProductCard).join("")}</div>` : holoEmpty("No products match", "Try a broader search, a different category or clear the price filters.")}</div></section>`;
  document.querySelector("#filter-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = holoForm(event.currentTarget);
    storeState.filters = {...storeState.filters, ...values, semantic: event.currentTarget.elements.semantic.checked};
    holoLoading(document.querySelector("#catalog-results"), "Searching the catalog…");
    try {
      await storeLoadProducts();
      document.querySelector("#catalog-results").innerHTML = storeState.products.length ? `<div class="product-grid">${storeState.products.map(storeProductCard).join("")}</div>` : holoEmpty("No products match", "Try a broader search or clear the filters.");
    } catch (error) {
      document.querySelector("#catalog-results").innerHTML = `<div class="notice-inline error" role="alert">${holoEscape(holoErrorText(error))}</div>`;
    }
  });
}

async function storeProduct(productId) {
  const data = await holoApi(`/api/products/${productId}`);
  const product = data.product;
  storeState.currentProduct = product;
  const options = product.variants.map((variant) => `<option value="${variant.id}" data-price="${holoEscape(variant.price.formatted)}" data-stock="${variant.stock}" ${variant.stock === 0 ? "disabled" : ""}>${holoEscape(variant.name)} · ${holoEscape(variant.sku)} · ${holoEscape(variant.price.formatted)} · ${variant.stock} available</option>`).join("");
  storeApp.innerHTML = `<nav class="small-text" aria-label="Breadcrumb"><a href="#/">Shop</a> / ${holoEscape(product.category.name)}</nav>
    <article class="product-detail"><img src="${holoEscape(product.image_url)}" alt="${holoEscape(product.name)} synthetic product illustration" width="640" height="480"><div class="product-info"><span class="badge">${holoEscape(product.category.name)}</span><h1>${holoEscape(product.name)}</h1><p class="description">${holoEscape(product.description)}</p><p class="muted">${holoEscape(product.details)}</p>
    <form id="add-to-cart" class="detail-panel stack"><div><span class="muted small-text">Server-owned price</span><div id="detail-price" class="price">${holoEscape(product.variants[0]?.price.formatted || "Unavailable")}</div></div>
    <label>Option / SKU<select name="variant_id" required>${options}</select></label><label>Quantity<input name="quantity" type="number" min="1" max="99" value="1" required></label><button class="button primary" type="submit" ${product.total_stock === 0 ? "disabled" : ""}>Add to cart</button><div id="add-error" class="form-error" role="alert" hidden></div></form></div></article>
    <section><div class="section-heading"><div><p class="eyebrow">Vector similarity</p><h2>You may also like</h2><p>Offline deterministic recommendations · ${holoEscape(data.provider)}</p></div></div>${data.recommendations.length ? `<div class="product-grid">${data.recommendations.map(storeProductCard).join("")}</div>` : holoEmpty("No close matches yet", "Similar item recommendations appear as the catalog grows.")}</section>`;
  const form = document.querySelector("#add-to-cart");
  const select = form.elements.variant_id;
  const updatePrice = () => {
    const option = select.selectedOptions[0];
    document.querySelector("#detail-price").textContent = option?.dataset.price || "Unavailable";
    form.elements.quantity.max = option?.dataset.stock || 1;
  };
  select.addEventListener("change", updatePrice);
  updatePrice();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!storeRequireAuth()) return;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const values = holoForm(form);
      storeState.cart = await holoApi(`/api/cart/items/${Number(values.variant_id)}`, {method: "PUT", body: {quantity: Number(values.quantity)}});
      storeState.lastOrder = null;
      storeState.quote = null;
      storeState.idempotencyKey = null;
      storeUpdateCartCount();
      holoNotify(`${product.name} added to your cart.`);
    } catch (error) {
      const target = document.querySelector("#add-error");
      target.textContent = holoErrorText(error);
      target.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
  if (HoloSession.user?.ai_consent) holoApi("/api/me/ai-events", {method: "POST", body: {product_id: product.id, event_type: "view"}}).catch(() => {});
}

async function storeCart() {
  if (!HoloSession.user) {
    storeApp.innerHTML = holoEmpty("Sign in to view your cart", "Your cart is private to your buyer account.", `<button class="button primary" type="button" data-open-auth>Sign in</button>`);
    return;
  }
  await storeRefreshCart();
  const cart = storeState.cart;
  if (!cart.items.length) {
    storeApp.innerHTML = holoEmpty("Your cart is ready for something good", "Browse the synthetic collection and choose a product variant.", `<a class="button primary" href="#/">Browse products</a>`);
    return;
  }
  const items = cart.items.map((item) => `<article class="cart-item"><div><h3>${holoEscape(item.product_name)}</h3><p class="muted">${holoEscape(storeVariantLabel(item.variant_name))} · ${holoEscape(item.sku)}</p><span class="badge ${item.available ? "" : "danger"}">${item.available ? `${item.stock} available` : "Unavailable"}</span></div><div><strong>${holoEscape(item.line_total.formatted)}</strong><form class="quantity-form" data-cart-variant="${item.variant_id}"><label>Qty<input type="number" name="quantity" min="0" max="99" value="${item.quantity}" required aria-label="Quantity for ${holoEscape(item.product_name)}"></label><button class="button secondary small" type="submit">Update</button><button class="button danger small" type="button" data-remove-variant="${item.variant_id}">Remove</button></form></div></article>`).join("");
  storeApp.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Your selection</p><h1>Shopping cart</h1></div><a href="#/">Continue shopping</a></div><div class="cart-layout"><section class="card">${items}</section><aside class="card"><h2>Subtotal</h2><div class="summary-row total"><span>Items</span><span>${holoEscape(cart.subtotal.formatted)}</span></div><p class="muted small-text">Shipping and synthetic tax are calculated by the server at checkout. No client price is trusted.</p><a class="button primary" href="#/checkout">Continue to checkout</a></aside></div>`;
  document.querySelectorAll("[data-cart-variant]").forEach((form) => form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const variantId = form.dataset.cartVariant;
    const quantity = Number(form.elements.quantity.value);
    try {
      storeState.cart = await holoApi(`/api/cart/items/${variantId}`, {method: "PUT", body: {quantity}});
      await storeCart();
    } catch (error) { holoNotify(holoErrorText(error), true); }
  }));
}

function storeAddress(value = {}) {
  return `<div class="form-grid"><label>Full name<input name="name" autocomplete="name" required maxlength="80" value="${holoEscape(value.name || HoloSession.user?.name || "")}"></label><label>Country<select name="country" required>${["LT", "LV", "EE"].map((country) => `<option value="${country}" ${value.country === country ? "selected" : ""}>${country}</option>`).join("")}</select></label><label class="full">Address line 1<input name="line1" autocomplete="address-line1" required maxlength="120" value="${holoEscape(value.line1 || "")}"></label><label class="full">Address line 2 <span class="muted">optional</span><input name="line2" autocomplete="address-line2" maxlength="120" value="${holoEscape(value.line2 || "")}"></label><label>City<input name="city" autocomplete="address-level2" required maxlength="80" value="${holoEscape(value.city || "")}"></label><label>Postal code<input name="postal_code" autocomplete="postal-code" required maxlength="20" value="${holoEscape(value.postal_code || "")}"></label></div>`;
}

async function storeCheckout() {
  if (!HoloSession.user) {
    storeApp.innerHTML = holoEmpty("Sign in to check out", "Checkout quotes and orders are isolated to your account.", `<button class="button primary" type="button" data-open-auth>Sign in</button>`);
    return;
  }
  await storeRefreshCart();
  if (!storeState.cart.items.length && !storeState.lastOrder) {
    storeApp.innerHTML = holoEmpty("Your cart is empty", "Add a product before requesting a checkout quote.", `<a class="button primary" href="#/">Browse products</a>`);
    return;
  }
  if (storeState.lastOrder) {
    storeConfirmation(storeState.lastOrder);
    return;
  }
  const shipping = await holoApi("/api/shipping-methods");
  const quote = storeState.quote;
  const address = quote?.address || {};
  const shippingOptions = shipping.items.map((method) => `<option value="${method.id}" ${quote?.shipping.id === method.id ? "selected" : ""}>${holoEscape(method.name)} · ${holoEscape(method.price.formatted)} · ${holoEscape(method.estimated_days)} · ${holoEscape(method.countries.join(", "))}</option>`).join("");
  storeApp.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Server-verified checkout</p><h1>Delivery &amp; payment</h1><p>Synthetic addresses only. Supported countries: LT, LV, EE.</p></div></div><div class="cart-layout"><form id="quote-form" class="card stack"><h2>Delivery address</h2>${storeAddress(address)}<h2>Shipping</h2><label>Method<select name="shipping_method_id" required>${shippingOptions}</select></label><fieldset><legend class="muted small-text">Payment flow</legend><label class="check-label"><input type="radio" name="payment_method" value="test" ${quote?.payment_method !== "manual" ? "checked" : ""}> Isolated synthetic provider</label><label class="check-label"><input type="radio" name="payment_method" value="manual" ${quote?.payment_method === "manual" ? "checked" : ""}> Manual / offline verification</label></fieldset><p class="muted small-text">Tax is a configurable synthetic flat rate, not a tax-compliance service. Test payments never charge or refund real accounts.</p><button class="button secondary" type="submit">${quote ? "Recalculate quote" : "Review server quote"}</button><div id="checkout-error" class="form-error" role="alert" hidden></div></form><aside class="card" id="quote-summary">${quote ? storeQuoteSummary(quote) : `<h2>Quote required</h2><p class="muted">The server will verify current SKU prices, stock, shipping and tax before creating an order.</p>`}</aside></div>`;
  document.querySelector("#quote-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const values = holoForm(form);
    const payload = {address: {name: values.name, line1: values.line1, line2: values.line2, city: values.city, postal_code: values.postal_code, country: values.country}, shipping_method_id: Number(values.shipping_method_id), payment_method: values.payment_method};
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      storeState.quote = await holoApi("/api/checkout/quote", {method: "POST", body: payload});
      storeState.idempotencyKey = crypto.randomUUID();
      await storeCheckout();
    } catch (error) {
      const target = document.querySelector("#checkout-error");
      target.textContent = holoErrorText(error);
      target.hidden = false;
      button.disabled = false;
    }
  });
  document.querySelector("#place-order")?.addEventListener("click", storePlaceOrder);
}

function storeQuoteSummary(quote) {
  const items = quote.items.map((item) => `<div class="summary-row"><span>${holoEscape(item.product_name)} × ${item.quantity}<br><small class="muted">${holoEscape(storeVariantLabel(item.variant_name))}</small></span><span>${holoEscape(holoMoney(item.line_total_cents))}</span></div>`).join("");
  return `<h2>Your quote</h2><p class="small-text muted">Version ${quote.version} · expires ${holoEscape(new Date(quote.expires_at).toLocaleString())}</p>${items}<div class="summary-row"><span>Subtotal</span><span>${holoEscape(quote.subtotal.formatted)}</span></div><div class="summary-row"><span>Shipping</span><span>${holoEscape(quote.shipping_cost.formatted)}</span></div><div class="summary-row"><span>Synthetic tax</span><span>${holoEscape(quote.tax.formatted)}</span></div><div class="summary-row total"><span>Total</span><span>${holoEscape(quote.total.formatted)}</span></div><button id="place-order" class="button primary" type="button">Place order</button><p class="small-text muted">Safe retry uses the same quote and idempotency key. Stock is reserved atomically.</p>`;
}

async function storePlaceOrder() {
  const button = document.querySelector("#place-order");
  if (!button || !storeState.quote || !storeState.idempotencyKey) return;
  button.disabled = true;
  button.textContent = "Placing order…";
  try {
    const order = await holoApi("/api/checkout/orders", {method: "POST", body: {quote_id: storeState.quote.id, quote_hash: storeState.quote.quote_hash, idempotency_key: storeState.idempotencyKey}});
    storeState.lastOrder = order;
    storeState.quote = null;
    storeState.idempotencyKey = null;
    await storeRefreshCart();
    storeConfirmation(order);
  } catch (error) {
    if (error.code === "quote_conflict" || error.code === "quote_expired") {
      storeState.quote = null;
      storeState.idempotencyKey = null;
      holoNotify("The quote changed. Review a new server quote before retrying.", true);
      await storeCheckout();
    } else {
      holoNotify(`${holoErrorText(error)} Retry uses the same idempotency key.`, true);
      button.disabled = false;
      button.textContent = "Retry order";
    }
  }
}

function storeConfirmation(order) {
  storeApp.innerHTML = `<section class="empty-state"><div class="empty-icon" aria-hidden="true">✓</div><p class="eyebrow">Order created atomically</p><h1>${holoEscape(order.order_number)}</h1><p>Status: <strong>${holoEscape(order.status)}</strong> · Total: <strong>${holoEscape(order.total.formatted)}</strong></p><p class="muted">${order.payment_method === "manual" ? "A staff member must verify your offline payment before fulfilment." : "Use the isolated simulator to exercise the signed webhook. No real charge occurs."}</p><div class="button-row center"><a class="button secondary" href="#/orders">View order history</a>${order.payment_method === "test" && order.status === "pending" ? `<button class="button primary" type="button" data-pay-order="${order.id}">Simulate signed payment</button>` : ""}<a class="button secondary" href="#/">Continue shopping</a></div></section>`;
}

async function storePayOrder(orderId) {
  try {
    const simulation = await holoApi("/api/payments/test/simulate", {method: "POST", body: {order_id: Number(orderId), outcome: "paid"}});
    const result = await holoApi("/api/payments/test/webhook", {method: "POST", body: simulation.raw_body, headers: {"X-HOLO-Signature": simulation.signature}});
    holoNotify(`Synthetic webhook accepted: ${result.status}. No real payment occurred.`);
    storeState.lastOrder = null;
    if (location.hash === "#/orders") await storeRoute();
    else location.hash = "#/orders";
  } catch (error) { holoNotify(holoErrorText(error), true); }
}

async function storeOrders() {
  if (!HoloSession.user) {
    storeApp.innerHTML = holoEmpty("Sign in to view orders", "Order history is visible only to its owner and authorized staff.", `<button class="button primary" type="button" data-open-auth>Sign in</button>`);
    return;
  }
  const data = await holoApi("/api/orders?page_size=50");
  if (!data.items.length) {
    storeApp.innerHTML = holoEmpty("No orders yet", "Your completed checkouts will appear here with their current state.", `<a class="button primary" href="#/">Start shopping</a>`);
    return;
  }
  storeApp.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Private to your account</p><h1>Order history</h1><p>${data.total} orders</p></div></div>${data.items.map((order) => `<article class="card order-card"><div class="order-header"><div><h2>${holoEscape(order.order_number)}</h2><span class="muted small-text">${holoEscape(new Date(order.created_at).toLocaleString())}</span></div><span class="badge ${order.status === "cancelled" || order.status === "expired" ? "danger" : order.status === "pending" ? "warning" : ""}">${holoEscape(order.status)}</span></div><ul class="order-items">${order.items.map((item) => `<li>${holoEscape(item.product_name)} · ${holoEscape(storeVariantLabel(item.variant_name))} × ${item.quantity}</li>`).join("")}</ul><div class="summary-row total"><span>Total</span><span>${holoEscape(order.total.formatted)}</span></div><div class="button-row">${order.status === "pending" ? `<button class="button danger small" type="button" data-cancel-order="${order.id}">Cancel &amp; restock</button>` : ""}${order.status === "pending" && order.payment_method === "test" ? `<button class="button primary small" type="button" data-pay-order="${order.id}">Simulate signed payment</button>` : ""}</div></article>`).join("")}`;
}

async function storeCancelOrder(orderId) {
  try {
    await holoApi(`/api/orders/${orderId}/cancel`, {method: "POST", body: {}});
    holoNotify("Order cancelled and reserved stock restored.");
    await storeOrders();
  } catch (error) { holoNotify(holoErrorText(error), true); }
}

async function storeAccount() {
  if (!HoloSession.user) {
    storeApp.innerHTML = `<section class="auth-card"><p class="eyebrow">Buyer account</p><h1>Privacy and orders</h1><p class="muted">Sign in to manage your cart, order history and optional AI signals.</p><button class="button primary" type="button" data-open-auth>Sign in or create account</button></section>`;
    return;
  }
  const user = HoloSession.user;
  storeApp.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Account &amp; privacy</p><h1>${holoEscape(user.name)}</h1><p>${holoEscape(user.email)} · ${holoEscape(user.role)}</p></div></div><div class="admin-grid"><section class="card stack"><h2>Optional AI personalization</h2><p class="muted">Similar-item recommendations work without an account profile. Personalized signals are collected only with opt-in consent, expire after your chosen retention period and never get forwarded to an AI provider.</p><form id="consent-form" class="stack"><label class="check-label"><input type="checkbox" name="enabled" ${user.ai_consent ? "checked" : ""}> Allow view, search and purchase signals</label><label>Retention days<input type="number" name="retention_days" min="1" max="90" value="${user.ai_retention_days}" required></label><button class="button primary" type="submit">Save AI consent</button></form><button id="delete-ai" class="button danger" type="button">Delete AI data &amp; revoke consent</button></section><section class="card stack"><h2>Session &amp; Telegram</h2><p class="muted">Telegram login uses signed, expiring initData with replay protection. Notification messages require separate opt-in.</p>${user.telegram_linked ? `<form id="telegram-consent"><label class="check-label"><input type="checkbox" name="enabled" ${user.telegram_notifications ? "checked" : ""}> Allow order notifications</label><button class="button secondary" type="submit">Save Telegram consent</button></form>` : `<p class="notice-inline">Open this storefront inside your configured Telegram Mini App to link a synthetic or real Telegram identity. Ordinary web accounts work without Telegram.</p>`}<button class="button secondary" type="button" data-switch-account>Switch account</button><button class="button danger" type="button" data-logout>Sign out</button></section></div>`;
  document.querySelector("#consent-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    try {
      const result = await holoApi("/api/me/ai-consent", {method: "PUT", body: {enabled: form.elements.enabled.checked, retention_days: Number(form.elements.retention_days.value)}});
      HoloSession.user.ai_consent = result.enabled;
      HoloSession.user.ai_retention_days = result.retention_days;
      holoNotify("AI privacy preferences saved.");
    } catch (error) { holoNotify(holoErrorText(error), true); }
  });
  document.querySelector("#delete-ai").addEventListener("click", async () => {
    try {
      const result = await holoApi("/api/me/ai-data", {method: "DELETE"});
      HoloSession.user.ai_consent = false;
      holoNotify(`Deleted ${result.deleted_events} AI events and revoked consent.`);
      await storeAccount();
    } catch (error) { holoNotify(holoErrorText(error), true); }
  });
  document.querySelector("#telegram-consent")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const result = await holoApi("/api/me/telegram-consent", {method: "PUT", body: {enabled: event.currentTarget.elements.enabled.checked}});
      HoloSession.user.telegram_notifications = result.enabled;
      holoNotify("Telegram notification preference saved.");
    } catch (error) { holoNotify(holoErrorText(error), true); }
  });
}

function storeRequireAuth() {
  if (HoloSession.user) return true;
  authDialog.showModal();
  return false;
}

function storeRenderError(error) {
  storeApp.innerHTML = `<section class="empty-state"><h1>We couldn’t load this page</h1><p role="alert">${holoEscape(holoErrorText(error))}</p><button class="button primary" type="button" data-retry-route>Try again</button></section>`;
}

async function storeRoute() {
  const hash = location.hash || "#/";
  holoLoading(storeApp, "Loading…");
  document.querySelector("#main").focus({preventScroll: true});
  try {
    if (hash.startsWith("#/product/")) await storeProduct(Number(hash.split("/").pop()));
    else if (hash === "#/cart") await storeCart();
    else if (hash === "#/checkout") await storeCheckout();
    else if (hash === "#/orders") await storeOrders();
    else if (hash === "#/account") await storeAccount();
    else await storeHome();
  } catch (error) {
    if (error.status === 401) {
      holoClearSession();
      storeRenderError(new HoloError("Your session expired. Sign in and retry.", 401, "session_expired"));
    } else storeRenderError(error);
  }
}

async function storeLogin(form, register = false) {
  const errorTarget = document.querySelector("#auth-error");
  errorTarget.hidden = true;
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const values = holoForm(form);
    const data = await holoApi(register ? "/api/auth/register" : "/api/auth/login", {method: "POST", body: values});
    holoSetSession(data);
    authDialog.close();
    form.reset();
    await storeRefreshCart();
    holoNotify(`Signed in as ${data.user.email}.`);
    await storeRoute();
  } catch (error) {
    errorTarget.textContent = holoErrorText(error);
    errorTarget.hidden = false;
  } finally { button.disabled = false; }
}

async function storeLogout() {
  try { await holoApi("/api/auth/logout", {method: "POST", body: {}}); } catch {}
  holoClearSession();
  storeState.quote = null;
  storeState.lastOrder = null;
  await storeRefreshCart();
  holoNotify("Signed out. Your previous session was revoked.");
  await storeRoute();
}

async function storeInit() {
  document.querySelector("#login-form").addEventListener("submit", (event) => { event.preventDefault(); storeLogin(event.currentTarget); });
  document.querySelector("#register-form").addEventListener("submit", (event) => { event.preventDefault(); storeLogin(event.currentTarget, true); });
  document.querySelector("#login-tab").addEventListener("click", () => {
    document.querySelector("#login-form").hidden = false;
    document.querySelector("#register-form").hidden = true;
    document.querySelector("#login-tab").setAttribute("aria-selected", "true");
    document.querySelector("#register-tab").setAttribute("aria-selected", "false");
  });
  document.querySelector("#register-tab").addEventListener("click", () => {
    document.querySelector("#login-form").hidden = true;
    document.querySelector("#register-form").hidden = false;
    document.querySelector("#login-tab").setAttribute("aria-selected", "false");
    document.querySelector("#register-tab").setAttribute("aria-selected", "true");
  });
  document.addEventListener("click", async (event) => {
    const target = event.target.closest("button, a");
    if (!target) return;
    if (target.hasAttribute("data-close-dialog")) authDialog.close();
    if (target.hasAttribute("data-open-auth")) authDialog.showModal();
    if (target.hasAttribute("data-demo-buyer")) {
      const form = document.querySelector("#login-form");
      form.elements.email.value = "buyer@holo.test";
      form.elements.password.value = "HoloBuyer!2026";
    }
    if (target.hasAttribute("data-logout")) await storeLogout();
    if (target.hasAttribute("data-switch-account")) { await storeLogout(); authDialog.showModal(); }
    if (target.dataset.payOrder) await storePayOrder(target.dataset.payOrder);
    if (target.dataset.cancelOrder) await storeCancelOrder(target.dataset.cancelOrder);
    if (target.dataset.removeVariant) {
      try { storeState.cart = await holoApi(`/api/cart/items/${target.dataset.removeVariant}`, {method: "PUT", body: {quantity: 0}}); await storeCart(); } catch (error) { holoNotify(holoErrorText(error), true); }
    }
    if (target.hasAttribute("data-retry-route")) await storeRoute();
  });
  window.addEventListener("hashchange", storeRoute);
  try {
    HoloSession.config = await holoApi("/api/config");
    document.querySelector("#demo-logins").hidden = !HoloSession.config.demo_mode;
    const telegramData = window.Telegram?.WebApp?.initData;
    if (telegramData) {
      const data = await holoApi("/api/auth/telegram", {method: "POST", body: {init_data: telegramData}});
      holoSetSession(data, true);
      window.Telegram.WebApp.ready();
      window.Telegram.WebApp.expand();
    } else {
      const session = await holoApi("/api/auth/session");
      if (session.user) holoSetSession(session);
    }
    const [categories] = await Promise.all([holoApi("/api/categories"), storeRefreshCart()]);
    storeState.categories = categories.items;
    await storeRoute();
  } catch (error) { storeRenderError(error); }
}

storeInit();
