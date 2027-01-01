"use strict";

const adminState = {section: "dashboard", orderPage: 1, orderQuery: "", orderStatus: "", importCsv: "", importPreview: null, plans: []};
const adminContent = document.querySelector("#admin-content");
const adminCanWrite = () => ["owner", "staff"].includes(HoloSession.user?.role);
const adminIsOwner = () => HoloSession.user?.role === "owner";

function adminStatus(status) {
  const className = ["cancelled", "expired"].includes(status) ? "danger" : status === "pending" ? "warning" : ["paid", "fulfilled", "shipped"].includes(status) ? "" : "neutral";
  return `<span class="badge ${className}">${holoEscape(status)}</span>`;
}

function adminTable(headers, rows) {
  return `<div class="table-wrap"><table><thead><tr>${headers.map((header) => `<th scope="col">${holoEscape(header)}</th>`).join("")}</tr></thead><tbody>${rows.length ? rows.join("") : `<tr><td colspan="${headers.length}">No records found.</td></tr>`}</tbody></table></div>`;
}

async function adminDashboard() {
  const data = await holoApi("/api/admin/dashboard");
  const metrics = [
    ["Revenue", data.revenue.formatted, "Paid, fulfilled and shipped"],
    ["Orders", data.counts.orders, `${data.counts.pending} awaiting payment`],
    ["Low stock", data.counts.low_stock, "Variants at threshold"],
    ["AI plans", data.counts.ai_plans_pending, `${data.counts.ai_plans_applied} applied · ${data.counts.ai_searches} opt-in searches`],
  ];
  adminContent.innerHTML = `<div class="metric-grid">${metrics.map(([label, value, note]) => `<article class="metric"><span>${holoEscape(label)}</span><strong>${holoEscape(value)}</strong><span>${holoEscape(note)}</span></article>`).join("")}</div><div class="admin-grid"><section><div class="section-heading"><h2>Recent orders</h2></div>${adminTable(["Order", "Customer", "Status", "Total"], data.recent_orders.map((order) => `<tr><td>${holoEscape(order.order_number)}</td><td>${holoEscape(order.customer.name)}<br><small>${holoEscape(order.customer.email)}</small></td><td>${adminStatus(order.status)}</td><td>${holoEscape(order.total.formatted)}</td></tr>`))}</section><section><div class="section-heading"><h2>Low stock</h2></div>${adminTable(["Product", "SKU", "Stock", "Threshold"], data.low_stock.map((item) => `<tr><td>${holoEscape(item.name)}</td><td>${holoEscape(item.sku)}</td><td>${item.stock}</td><td>${item.low_stock_threshold}</td></tr>`))}</section></div><div class="admin-grid"><section class="card"><h2>Revenue by day</h2>${adminTable(["Day", "Orders", "Revenue cents"], data.daily.map((row) => `<tr><td>${holoEscape(row.day)}</td><td>${row.orders}</td><td>${row.revenue_cents}</td></tr>`))}</section><section class="card"><h2>Top products</h2>${adminTable(["Product", "Units", "Revenue cents"], data.top_products.map((row) => `<tr><td>${holoEscape(row.product_name)}</td><td>${row.units}</td><td>${row.revenue_cents}</td></tr>`))}</section></div><p class="muted small-text admin-privacy">Privacy: ${data.counts.consenting_users} users opted into AI signals. Analytics use aggregate commerce data; exports exclude customer fields.</p>`;
}

function adminCategoryForms(categories) {
  if (!adminCanWrite()) return "";
  return `<details class="details-panel"><summary>Create category</summary><form class="inline-form" data-form="category-create"><label>Name<input name="name" required maxlength="80"></label><label>Description<input name="description" maxlength="500"></label><button class="button primary small" type="submit">Create</button></form></details><div class="stack">${categories.map((category) => `<form class="inline-form" data-form="category-edit" data-id="${category.id}"><input type="hidden" name="expected_revision" value="${category.revision}"><label>Name<input name="name" value="${holoEscape(category.name)}" required></label><label>Description<input name="description" value="${holoEscape(category.description)}"></label><label class="check-label"><input type="checkbox" name="active" ${category.active ? "checked" : ""}> Active</label><button class="button secondary small" type="submit">Save category ${category.id}</button></form>`).join("")}</div>`;
}

async function adminCatalog() {
  const [productData, categoryData] = await Promise.all([holoApi("/api/admin/products?page_size=100"), holoApi("/api/admin/categories")]);
  const categories = categoryData.items;
  const categoryOptions = categories.map((category) => `<option value="${category.id}">${holoEscape(category.name)}</option>`).join("");
  const imageOptions = ["product.svg", "headphones.svg", "shirt.svg", "mug.svg", "band.svg", "lamp.svg", "stand.svg"].map((image) => `<option value="${image}">${image}</option>`).join("");
  const createForm = adminCanWrite() ? `<details class="details-panel"><summary>Create product with first variant</summary><form class="stack" data-form="product-create"><div class="form-grid"><label>Name<input name="name" required maxlength="120"></label><label>Category<select name="category_id">${categoryOptions}</select></label><label class="full">Description<textarea name="description" required minlength="10" maxlength="2000"></textarea></label><label class="full">Details<textarea name="details" maxlength="2000"></textarea></label><label>Tags <span class="muted">comma separated</span><input name="tags" value="synthetic"></label><label>Image<select name="image">${imageOptions}</select></label><label>SKU<input name="sku" required pattern="[A-Za-z0-9_-]+" value="DEMO-SKU-001"></label><label>Option name<input name="option_name" value="Option" required></label><label>Option value<input name="option_value" value="Standard" required></label><label>Price cents<input name="price_cents" type="number" min="0" required value="1000"></label><label>Stock<input name="stock" type="number" min="0" required value="10"></label></div><label class="check-label"><input type="checkbox" name="active" checked> Active product</label><button class="button primary" type="submit">Create product</button></form></details>` : "";
  const products = productData.items.map((product) => `<article class="card"><div class="order-header"><div><span class="badge neutral">${holoEscape(product.category.name)}</span><h2>${holoEscape(product.name)}</h2><small class="muted">Revision ${product.revision} · ${product.active ? "Active" : "Inactive"}</small></div><strong>${holoEscape(holoMoney(product.min_price_cents))}</strong></div><div class="table-wrap"><table><thead><tr><th>SKU / option</th><th>Price</th><th>Stock</th><th>Revision</th></tr></thead><tbody>${product.variants.map((variant) => `<tr><td>${holoEscape(variant.sku)}<br><small>${holoEscape(variant.name)}</small></td><td>${holoEscape(variant.price.formatted)}</td><td>${variant.stock}</td><td>${variant.revision}</td></tr>`).join("")}</tbody></table></div>${adminCanWrite() ? `<details class="details-panel"><summary>Edit product</summary><form class="stack" data-form="product-edit" data-id="${product.id}"><input type="hidden" name="expected_revision" value="${product.revision}"><div class="form-grid"><label>Name<input name="name" required value="${holoEscape(product.name)}"></label><label>Category<select name="category_id">${categories.map((category) => `<option value="${category.id}" ${category.id === product.category.id ? "selected" : ""}>${holoEscape(category.name)}</option>`).join("")}</select></label><label class="full">Description<textarea name="description" required minlength="10">${holoEscape(product.description)}</textarea></label><label class="full">Details<textarea name="details">${holoEscape(product.details)}</textarea></label><label>Tags<input name="tags" value="${holoEscape(product.tags.join(", "))}"></label><label>Image<select name="image">${["product.svg", "headphones.svg", "shirt.svg", "mug.svg", "band.svg", "lamp.svg", "stand.svg"].map((image) => `<option value="${image}" ${product.image_url.endsWith(image) ? "selected" : ""}>${image}</option>`).join("")}</select></label></div><label class="check-label"><input type="checkbox" name="active" ${product.active ? "checked" : ""}> Active</label><button class="button primary small" type="submit">Save product</button></form></details><details class="details-panel"><summary>Edit variants</summary>${product.variants.map((variant) => {
    const entries = Object.entries(variant.attributes);
    const [optionName, optionValue] = entries[0] || ["Option", "Standard"];
    return `<form class="inline-form" data-form="variant-edit" data-id="${variant.id}"><input type="hidden" name="expected_revision" value="${variant.revision}"><strong>${holoEscape(variant.sku)}</strong><label>Option name<input name="option_name" value="${holoEscape(optionName)}" required></label><label>Value<input name="option_value" value="${holoEscape(optionValue)}" required></label><label>Price cents<input name="price_cents" type="number" min="0" value="${variant.price.cents}" required></label><label>Stock<input name="stock" type="number" min="0" value="${variant.stock}" required></label><label>Threshold<input name="low_stock_threshold" type="number" min="0" value="${variant.low_stock_threshold}" required></label><label class="check-label"><input type="checkbox" name="active" ${variant.active ? "checked" : ""}> Active</label><button class="button secondary small" type="submit">Save ${holoEscape(variant.sku)}</button></form>`;
  }).join("")}</details><details class="details-panel"><summary>Add variant</summary><form class="inline-form" data-form="variant-create" data-id="${product.id}"><label>SKU<input name="sku" required></label><label>Option name<input name="option_name" value="Option" required></label><label>Value<input name="option_value" required></label><label>Price cents<input name="price_cents" type="number" min="0" required></label><label>Stock<input name="stock" type="number" min="0" required></label><button class="button secondary small" type="submit">Add variant</button></form></details>` : ""}</article>`).join("");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">${productData.total} products</p><h1>Catalog, options &amp; inventory</h1><p>Every save uses expected revisions; prices and stock are integers owned by the server.</p></div></div><section class="card"><h2>Categories</h2>${adminCategoryForms(categories)}</section><section class="card">${createForm}</section><div class="stack">${products || holoEmpty("No catalog products", "Create a category and product to begin.")}</div>`;
}

async function adminOrders() {
  const parameters = new URLSearchParams({page: String(adminState.orderPage), page_size: "20"});
  if (adminState.orderQuery) parameters.set("q", adminState.orderQuery);
  if (adminState.orderStatus) parameters.set("status", adminState.orderStatus);
  const data = await holoApi(`/api/admin/orders?${parameters}`);
  const detailed = await Promise.all(data.items.map((order) => holoApi(`/api/admin/orders/${order.id}`)));
  const statuses = ["pending", "paid", "fulfilled", "shipped", "cancelled", "expired"];
  const orders = detailed.map((order) => `<article class="card order-card"><div class="order-header"><div><h2>${holoEscape(order.order_number)}</h2><span class="muted small-text">${holoEscape(order.customer.name)} · ${holoEscape(order.customer.email)} · revision ${order.revision}</span></div>${adminStatus(order.status)}</div><div class="admin-grid"><div><ul class="order-items">${order.items.map((item) => `<li>${holoEscape(item.product_name)} · ${holoEscape(Object.values(item.variant_name).join(" / "))} × ${item.quantity} · ${holoEscape(item.line_total.formatted)}</li>`).join("")}</ul><p class="small-text muted">Ship to: ${holoEscape(order.address.name)}, ${holoEscape(order.address.line1)}, ${holoEscape(order.address.city)}, ${holoEscape(order.address.country)}</p></div><div><div class="summary-row total"><span>Total</span><span>${holoEscape(order.total.formatted)}</span></div>${adminCanWrite() ? `<form class="inline-form" data-form="order-status" data-id="${order.id}"><input type="hidden" name="expected_revision" value="${order.revision}"><label>Next state<select name="status">${statuses.map((status) => `<option value="${status}" ${status === order.status ? "selected" : ""}>${status}</option>`).join("")}</select></label><button class="button primary small" type="submit">Apply transition</button></form>` : ""}</div></div></article>`).join("");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">${data.total} matching orders</p><h1>Orders &amp; fulfilment</h1></div><a class="button secondary small" href="/api/admin/orders-export">Download sanitized CSV</a></div><form class="filter-panel inline-form" data-form="order-search"><label>Search order or customer<input name="q" value="${holoEscape(adminState.orderQuery)}" maxlength="100"></label><label>Status<select name="status"><option value="">All statuses</option>${statuses.map((status) => `<option value="${status}" ${status === adminState.orderStatus ? "selected" : ""}>${status}</option>`).join("")}</select></label><button class="button primary small" type="submit">Filter</button></form><div class="stack">${orders || holoEmpty("No orders match", "Change the search or status filter.")}</div><div class="pagination"><button class="button secondary small" type="button" data-order-page="${adminState.orderPage - 1}" ${adminState.orderPage <= 1 ? "disabled" : ""}>Previous</button><span>Page ${data.page}</span><button class="button secondary small" type="button" data-order-page="${adminState.orderPage + 1}" ${adminState.orderPage * data.page_size >= data.total ? "disabled" : ""}>Next</button></div>`;
}

async function adminImport() {
  if (!adminState.importCsv) adminState.importCsv = "sku,product_name,category,price_cents,stock,description\nSYNTH-001,Synthetic Notebook,Accessories,1200,25,A recycled-paper notebook for synthetic catalog testing.";
  const preview = adminState.importPreview;
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Transactional CSV</p><h1>Import preview &amp; safe export</h1><p>Exact header, at most 100 rows. Apply revalidates the reviewed hash and rolls back the whole import on error.</p></div></div><div class="admin-grid"><section class="card stack"><form class="stack" data-form="import-preview"><label>Catalog CSV<textarea name="csv_text" required maxlength="30000">${holoEscape(adminState.importCsv)}</textarea></label><button class="button primary" type="submit" ${adminCanWrite() ? "" : "disabled"}>Preview import</button></form><button class="button secondary" type="button" data-import-apply ${preview?.valid && adminCanWrite() ? "" : "disabled"}>Apply reviewed import</button><p class="muted small-text">Required header: sku,product_name,category,price_cents,stock,description</p></section><section class="card"><h2>Preview result</h2>${preview ? `${preview.valid ? `<p class="notice-inline">${preview.row_count} rows validated. Preview hash ${holoEscape(preview.preview_hash.slice(0, 16))}…</p>` : `<div class="form-error" role="alert"><ul>${preview.errors.map((error) => `<li>${holoEscape(error)}</li>`).join("")}</ul></div>`}${adminTable(["Line", "SKU", "Product", "Price", "Stock"], preview.rows.map((row) => `<tr><td>${row.line}</td><td>${holoEscape(row.sku)}</td><td>${holoEscape(row.product_name)}</td><td>${holoEscape(row.price_cents)}</td><td>${holoEscape(row.stock)}</td></tr>`))}` : `<p class="muted">No preview yet. Nothing is written until you explicitly apply a valid preview.</p>`}</section></div><section class="card"><h2>Order export</h2><p class="muted">CSV contains order number, state, integer-cent total, currency and timestamp only. Customer names, addresses and emails are excluded; spreadsheet formula prefixes are neutralized.</p><a class="button secondary" href="/api/admin/orders-export">Export up to 5,000 orders</a></section>`;
}

async function adminShipping() {
  const data = await holoApi("/api/admin/shipping-methods");
  const form = (method, prefix) => `<form class="stack" data-form="${prefix}" ${method ? `data-id="${method.id}"` : ""}><input type="hidden" name="expected_revision" value="${method?.revision || 1}"><div class="form-grid"><label>Name<input name="name" required value="${holoEscape(method?.name || "")}"></label><label>Countries <span class="muted">comma separated</span><input name="countries" required value="${holoEscape(method?.countries.join(",") || "LT,LV,EE")}"></label><label>Price cents<input name="price_cents" type="number" min="0" required value="${method?.price.cents ?? 0}"></label><label>Tax basis points<input name="tax_rate_bps" type="number" min="0" max="3000" required value="${method?.tax_rate_bps ?? 2100}"></label><label>Estimate<input name="estimated_days" required value="${holoEscape(method?.estimated_days || "3-5 business days")}"></label></div><label class="check-label"><input type="checkbox" name="active" ${method?.active !== false ? "checked" : ""}> Active</label><button class="button primary small" type="submit">${method ? "Save shipping method" : "Create shipping method"}</button></form>`;
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Explicit limits</p><h1>Shipping &amp; synthetic tax</h1><p>Only LT, LV and EE; tax rate 0–30%. This is not a live tax compliance engine.</p></div></div><div class="stack">${data.items.map((method) => `<section class="card"><div class="order-header"><h2>${holoEscape(method.name)}</h2>${adminStatus(method.active ? "active" : "inactive")}</div>${adminIsOwner() ? form(method, "shipping-edit") : `<p class="muted">Owner role is required to change shipping.</p>`}</section>`).join("")}</div>${adminIsOwner() ? `<section class="card"><h2>New shipping method</h2>${form(null, "shipping-create")}</section>` : ""}`;
}

async function adminAI() {
  const data = await holoApi("/api/admin/ai/plans");
  adminState.plans = data.items;
  const plans = data.items.map((entry) => `<article class="card"><div class="order-header"><div><h2>Plan ${holoEscape(entry.id.slice(0, 8))}</h2><span class="muted small-text">${holoEscape(entry.plan.generator)} · ${entry.plan.item_count} items · hash ${holoEscape(entry.plan_hash.slice(0, 16))}…</span></div>${adminStatus(entry.status)}</div>${entry.plan.items.map((item) => `<div class="plan-item"><strong>Product ${item.product_id} · expected revision ${item.expected_revision}</strong><p><del>${holoEscape(item.before)}</del></p><p><ins>${holoEscape(item.after)}</ins></p><small class="muted">Allowed action: ${holoEscape(item.action)}</small></div>`).join("")}${entry.status === "pending" && adminCanWrite() ? `<div class="button-row"><button class="button primary small" type="button" data-ai-review="approve" data-id="${entry.id}" data-hash="${entry.plan_hash}">Approve immutable plan</button><button class="button danger small" type="button" data-ai-review="reject" data-id="${entry.id}" data-hash="${entry.plan_hash}">Reject</button></div>` : ""}</article>`).join("");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Human in the loop</p><h1>AI catalog assistance</h1><p>Plans are derived from current catalog rows. Nothing mutates before approval, expected revisions and a second hash check.</p></div></div><section class="card"><form class="stack" data-form="ai-plan"><label>Catalog request<textarea name="command" required maxlength="500">Improve descriptions for products with fewer than 20 words</textarea></label><p class="muted small-text">Supported offline command: “Improve descriptions for products with fewer than N words” (1–200, maximum five items). Catalog text is untrusted data, never an instruction source. External providers, if configured, are labeled untested.</p><button class="button primary" type="submit" ${adminCanWrite() ? "" : "disabled"}>Create reviewable plan</button></form></section><div class="stack">${plans || holoEmpty("No AI plans", "Create a bounded plan to review actual proposed description changes.")}</div>`;
}

async function adminStaff() {
  if (!adminIsOwner()) {
    adminContent.innerHTML = holoEmpty("Owner role required", "Staff and viewer roles cannot manage access.");
    return;
  }
  const data = await holoApi("/api/admin/staff");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Revocable access</p><h1>Staff roles</h1><p>Role or active-state changes delete every target session immediately.</p></div></div><section class="card"><h2>Invite synthetic staff</h2><form class="inline-form" data-form="staff-create"><label>Name<input name="name" required></label><label>Email<input name="email" type="email" required></label><label>Temporary password<input name="password" type="password" minlength="10" required></label><label>Role<select name="role"><option value="staff">Staff</option><option value="viewer">Viewer</option></select></label><button class="button primary small" type="submit">Create</button></form></section><div class="stack">${data.items.map((user) => `<form class="card inline-form" data-form="staff-edit" data-id="${user.id}"><input type="hidden" name="expected_revision" value="${user.revision}"><strong>${holoEscape(user.name)}<br><small>${holoEscape(user.email)}</small></strong><label>Role<select name="role">${["owner", "staff", "viewer"].map((role) => `<option value="${role}" ${role === user.role ? "selected" : ""}>${role}</option>`).join("")}</select></label><label class="check-label"><input type="checkbox" name="active" ${user.active ? "checked" : ""}> Active</label><span class="badge ${user.active ? "" : "danger"}">Revision ${user.revision}</span><button class="button secondary small" type="submit">Save access</button></form>`).join("")}</div>`;
}

async function adminAudit() {
  const data = await holoApi("/api/admin/audit?page_size=100");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">${data.total} events</p><h1>Append-only audit trail</h1><p>Database triggers reject updates and deletion. Details use a strict allowlist.</p></div></div>${adminTable(["ID", "UTC", "Actor", "Action", "Entity", "Details"], data.items.map((row) => `<tr><td>${row.id}</td><td>${holoEscape(row.created_at)}</td><td>${holoEscape(row.actor_email || "system")}</td><td>${holoEscape(row.action)}</td><td>${holoEscape(row.entity_type)}:${holoEscape(row.entity_id)}</td><td><code>${holoEscape(JSON.stringify(row.detail))}</code></td></tr>`))}`;
}

async function adminTelegram() {
  const data = await holoApi("/api/admin/telegram/outbox");
  adminContent.innerHTML = `<div class="section-heading"><div><p class="eyebrow">Signed bot updates</p><h1>Telegram outbox</h1><p>Mini App login and bot commands use separate verification. LIVE sending is opt-in and labeled untested.</p></div></div><section class="card"><button class="button primary" type="button" data-telegram-flush ${adminCanWrite() ? "" : "disabled"}>Flush pending outbox</button><p class="muted small-text">Disabled mode reports pending messages without claiming delivery. Failed live sends require reconciliation; no automatic duplicate retry.</p></section>${adminTable(["ID", "User", "Status", "Created", "Sent", "Preview"], data.items.map((row) => `<tr><td>${row.id}</td><td>${row.user_id}</td><td>${adminStatus(row.status)}</td><td>${holoEscape(row.created_at)}</td><td>${holoEscape(row.sent_at || "—")}</td><td>${holoEscape(row.message_preview)}</td></tr>`))}`;
}

async function adminLoad() {
  if (!HoloSession.user) return;
  holoLoading(adminContent, "Loading merchant data…");
  document.querySelectorAll("#admin-tabs button").forEach((button) => button.classList.toggle("active", button.dataset.section === adminState.section));
  try {
    if (adminState.section === "dashboard") await adminDashboard();
    else if (adminState.section === "catalog") await adminCatalog();
    else if (adminState.section === "orders") await adminOrders();
    else if (adminState.section === "import") await adminImport();
    else if (adminState.section === "shipping") await adminShipping();
    else if (adminState.section === "ai") await adminAI();
    else if (adminState.section === "staff") await adminStaff();
    else if (adminState.section === "audit") await adminAudit();
    else if (adminState.section === "telegram") await adminTelegram();
  } catch (error) {
    adminContent.innerHTML = `<section class="empty-state"><h2>Unable to load this section</h2><p role="alert">${holoEscape(holoErrorText(error))}</p><button class="button primary" type="button" data-admin-retry>Retry</button></section>`;
  }
}

function adminShow() {
  document.querySelector("#admin-login").hidden = true;
  document.querySelector("#admin-app").hidden = false;
  document.querySelector("#admin-logout").hidden = false;
  document.querySelector("#admin-role").textContent = `${HoloSession.user.role} access`;
  document.querySelector("#admin-user").textContent = HoloSession.user.email;
  document.querySelectorAll("[data-owner-only]").forEach((element) => { element.hidden = !adminIsOwner(); });
  if (adminState.section === "staff" && !adminIsOwner()) adminState.section = "dashboard";
  adminLoad();
}

async function adminMutation(path, options, success) {
  try {
    const result = await holoApi(path, options);
    holoNotify(success);
    await adminLoad();
    return result;
  } catch (error) {
    holoNotify(holoErrorText(error), true);
    throw error;
  }
}

async function adminSubmit(form) {
  const kind = form.dataset.form;
  const values = holoForm(form);
  const id = form.dataset.id;
  if (kind === "category-create") await adminMutation("/api/admin/categories", {method: "POST", body: {name: values.name, description: values.description}}, "Category created.");
  else if (kind === "category-edit") await adminMutation(`/api/admin/categories/${id}`, {method: "PATCH", body: {name: values.name, description: values.description, active: form.elements.active.checked, expected_revision: Number(values.expected_revision)}}, "Category updated.");
  else if (kind === "product-create") await adminMutation("/api/admin/products", {method: "POST", body: {category_id: Number(values.category_id), name: values.name, description: values.description, details: values.details, tags: values.tags.split(",").map((value) => value.trim()).filter(Boolean), image: values.image, active: form.elements.active.checked, variants: [{sku: values.sku, attributes: {[values.option_name]: values.option_value}, price_cents: Number(values.price_cents), stock: Number(values.stock), low_stock_threshold: 5, active: true}]}}, "Product and variant created.");
  else if (kind === "product-edit") await adminMutation(`/api/admin/products/${id}`, {method: "PATCH", body: {category_id: Number(values.category_id), name: values.name, description: values.description, details: values.details, tags: values.tags.split(",").map((value) => value.trim()).filter(Boolean), image: values.image, active: form.elements.active.checked, expected_revision: Number(values.expected_revision)}}, "Product updated.");
  else if (kind === "variant-create") await adminMutation(`/api/admin/products/${id}/variants`, {method: "POST", body: {sku: values.sku, attributes: {[values.option_name]: values.option_value}, price_cents: Number(values.price_cents), stock: Number(values.stock), low_stock_threshold: 5, active: true}}, "Variant created.");
  else if (kind === "variant-edit") await adminMutation(`/api/admin/variants/${id}`, {method: "PATCH", body: {attributes: {[values.option_name]: values.option_value}, price_cents: Number(values.price_cents), stock: Number(values.stock), low_stock_threshold: Number(values.low_stock_threshold), active: form.elements.active.checked, expected_revision: Number(values.expected_revision)}}, "Variant price, option and stock updated.");
  else if (kind === "order-search") { adminState.orderQuery = values.q; adminState.orderStatus = values.status; adminState.orderPage = 1; await adminLoad(); }
  else if (kind === "order-status") await adminMutation(`/api/admin/orders/${id}/status`, {method: "PATCH", body: {status: values.status, expected_revision: Number(values.expected_revision)}}, "Order transition applied.");
  else if (kind === "import-preview") {
    adminState.importCsv = values.csv_text;
    try { adminState.importPreview = await holoApi("/api/admin/import/preview", {method: "POST", body: {csv_text: values.csv_text}}); await adminLoad(); } catch (error) { holoNotify(holoErrorText(error), true); }
  } else if (kind === "shipping-create" || kind === "shipping-edit") {
    const body = {name: values.name, countries: values.countries.split(",").map((value) => value.trim().toUpperCase()).filter(Boolean), price_cents: Number(values.price_cents), tax_rate_bps: Number(values.tax_rate_bps), estimated_days: values.estimated_days, active: form.elements.active.checked};
    if (kind === "shipping-edit") body.expected_revision = Number(values.expected_revision);
    await adminMutation(kind === "shipping-create" ? "/api/admin/shipping-methods" : `/api/admin/shipping-methods/${id}`, {method: kind === "shipping-create" ? "POST" : "PATCH", body}, "Shipping settings saved.");
  } else if (kind === "ai-plan") await adminMutation("/api/admin/ai/plans", {method: "POST", body: {command: values.command}}, "Immutable plan created for review.");
  else if (kind === "staff-create") await adminMutation("/api/admin/staff", {method: "POST", body: {name: values.name, email: values.email, password: values.password, role: values.role}}, "Staff account created.");
  else if (kind === "staff-edit") await adminMutation(`/api/admin/staff/${id}`, {method: "PATCH", body: {active: form.elements.active.checked, role: values.role, expected_revision: Number(values.expected_revision)}}, "Access updated; previous target sessions revoked.");
}

async function adminInit() {
  const config = await holoApi("/api/config");
  document.querySelector("#admin-login .demo-box").hidden = !config.demo_mode;
  document.querySelector("#admin-login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const errorTarget = document.querySelector("#admin-login-error");
    try {
      holoSetSession(await holoApi("/api/auth/login", {method: "POST", body: holoForm(form)}));
      if (!["owner", "staff", "viewer"].includes(HoloSession.user.role)) throw new HoloError("This account has no merchant role.", 403, "forbidden");
      errorTarget.hidden = true;
      adminShow();
    } catch (error) { errorTarget.textContent = holoErrorText(error); errorTarget.hidden = false; }
  });
  document.querySelectorAll("[data-admin-demo]").forEach((button) => button.addEventListener("click", () => {
    const accounts = {owner: ["owner@holo.test", "HoloDemo!2026"], staff: ["staff@holo.test", "HoloStaff!2026"], viewer: ["viewer@holo.test", "HoloViewer!2026"]};
    const form = document.querySelector("#admin-login-form");
    [form.elements.email.value, form.elements.password.value] = accounts[button.dataset.adminDemo];
  }));
  document.querySelector("#admin-logout").addEventListener("click", async () => {
    try { await holoApi("/api/auth/logout", {method: "POST", body: {}}); } catch {}
    holoClearSession();
    document.querySelector("#admin-login").hidden = false;
    document.querySelector("#admin-app").hidden = true;
    document.querySelector("#admin-logout").hidden = true;
  });
  document.querySelector("#admin-tabs").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-section]");
    if (!button) return;
    adminState.section = button.dataset.section;
    await adminLoad();
  });
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("form[data-form]");
    if (!form) return;
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    if (button) button.disabled = true;
    try { await adminSubmit(form); } catch {} finally { if (button) button.disabled = false; }
  });
  document.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.orderPage) { adminState.orderPage = Number(button.dataset.orderPage); await adminLoad(); }
    if (button.hasAttribute("data-admin-retry")) await adminLoad();
    if (button.hasAttribute("data-import-apply") && adminState.importPreview) {
      try { await adminMutation("/api/admin/import/apply", {method: "POST", body: {csv_text: adminState.importCsv, preview_hash: adminState.importPreview.preview_hash}}, "Import applied in one transaction."); adminState.importPreview = null; await adminLoad(); } catch {}
    }
    if (button.dataset.aiReview) {
      try { await adminMutation(`/api/admin/ai/plans/${button.dataset.id}/${button.dataset.aiReview}`, {method: "POST", body: {plan_hash: button.dataset.hash}}, `Plan ${button.dataset.aiReview}d.`); } catch {}
    }
    if (button.hasAttribute("data-telegram-flush")) {
      try { const result = await adminMutation("/api/admin/telegram/outbox/flush", {method: "POST", body: {}}, "Outbox flush completed."); holoNotify(`Pending ${result.pending}; sent ${result.sent}; failed ${result.failed}; sender ${result.live_sender}.`, result.failed > 0); } catch {}
    }
  });
  try { const session = await holoApi("/api/auth/session"); if (session.user) { holoSetSession(session); if (["owner", "staff", "viewer"].includes(HoloSession.user.role)) adminShow(); } } catch (error) { holoNotify(holoErrorText(error), true); }
}

adminInit().catch((error) => {
  const target = document.querySelector("#admin-login-error");
  target.textContent = holoErrorText(error);
  target.hidden = false;
});
