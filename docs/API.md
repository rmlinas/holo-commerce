# API contracts

Base URL for local development: `http://127.0.0.1:8000`. Interactive OpenAPI: `/api/docs`; schema: `/api/openapi.json`.

## Conventions

- JSON requests use `Content-Type: application/json`. First-party input models forbid unknown fields and bound strings, numbers, arrays, and CSV size. Telegram webhook models validate security-sensitive fields while ignoring additional provider metadata for forward compatibility.
- Outputs are constructed by allowlisted serializers rather than serializing database rows. `tests/test_response_contracts.py` asserts exact top-level and nested DTO keys, shared money/product/variant/order shapes, and sensitive-field exclusion. Some aggregate OpenAPI response schemas remain generic; this document and the exact-key contract tests are the normative DTO reference.
- Money is integer cents in EUR. A money DTO is `{ "cents": 12900, "currency": "EUR", "formatted": "€129.00" }`. Clients never submit authoritative prices or totals.
- Timestamps are UTC ISO-8601 strings. Pagination uses `page` and `page_size` and returns `items`, `total`, `page`, and `page_size` where applicable.
- Cookie sessions use `holo_session`. Send `X-CSRF-Token` on every cookie-authenticated mutation. Telegram memory sessions use `Authorization: Bearer <token>` and the same CSRF header.
- Errors have status-appropriate codes:

```json
{
  "error": {
    "code": "quote_conflict",
    "message": "Cart, price or shipping changed; review a new quote"
  }
}
```

Validation errors use `error.code = "validation_error"` and an `error.fields` array containing field, type, and message. Internal errors do not return stack traces or credentials.

## Roles

| Capability | Customer | Viewer | Staff | Owner |
|---|:---:|:---:|:---:|:---:|
| Own cart/orders/profile | yes | yes | yes | yes |
| Read merchant data | no | yes | yes | yes |
| Catalog/order/AI mutations | no | no | yes | yes |
| Shipping/staff management | no | no | no | yes |

Authentication is evaluated on every sensitive route and repeated inside staff/admin write transactions so revocation cannot slip between the outer check and mutation. Disabled users and revoked sessions receive 401; insufficient roles receive 403; another customer's order receives 404.

## Public and session routes

| Method and path | Purpose |
|---|---|
| `GET /api/health` | DB integrity and current migration version |
| `GET /api/config` | Public demo/provider flags and checkout limits; never secrets |
| `GET /api/categories` | Active categories |
| `GET /api/products` | `q`, `category`, `min_price`, `max_price`, `sort`, `semantic`, `page`, `page_size` |
| `GET /api/products/{id}` | Product, active variants, similar items, provider label |
| `GET /api/shipping-methods` | Active methods, countries, price, synthetic tax basis points |
| `GET /api/auth/session` | Current session or `{ "user": null, "csrf_token": null }` |
| `GET /api/auth/me` | Strict current session; 401 when absent/expired/revoked |
| `POST /api/auth/register` | `{name,email,password}`; always creates a customer |
| `POST /api/auth/login` | `{email,password}`; revokes the presented old session |
| `POST /api/auth/logout` | CSRF-protected current-session revocation |
| `POST /api/auth/telegram` | `{init_data}`; returns user, CSRF, and Mini App bearer token |

Product search prices are cents. `sort` allows `featured`, `price_asc`, `price_desc`, and `name`. Semantic search returns `provider` and optional `semantic_score`; offline results are deterministic.

## Cart and checkout

| Method and path | Input and behavior |
|---|---|
| `GET /api/cart` | Current user's items and server subtotal |
| `PUT /api/cart/items/{variant_id}` | `{ "quantity": 0..99 }`; zero removes; maximum 50 units per cart |
| `DELETE /api/cart` | Clears only the current user's cart |
| `POST /api/checkout/quote` | Address, shipping method, and `manual` or `test` payment method |
| `POST /api/checkout/orders` | `quote_id`, `quote_hash`, `idempotency_key`; atomically reserves stock |
| `GET /api/orders` | Current user's paginated history |
| `GET /api/orders/{id}` | Owner-only detail |
| `POST /api/orders/{id}/cancel` | Pending-order cancellation and exactly-once restock |

Address DTO:

```json
{
  "name": "Synthetic Buyer",
  "line1": "1 Example Street",
  "line2": "",
  "city": "Vilnius",
  "postal_code": "LT-01000",
  "country": "LT"
}
```

Quote creation:

```bash
curl -X POST http://127.0.0.1:8000/api/checkout/quote \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <session-csrf>' \
  --data '{"address":{"name":"Synthetic Buyer","line1":"1 Example Street","line2":"","city":"Vilnius","postal_code":"LT-01000","country":"LT"},"shipping_method_id":1,"payment_method":"test"}'
```

The quote contains version, items and revisions, address, shipping, subtotal/shipping/tax/total, expiry, `quote_hash`, and explicit limits. Order creation recomputes the quote. Changed cart/content/shipping produces 409 `quote_conflict`; insufficient stock produces 409 and rolls back the entire order.

The same idempotency key and payload returns the original order with `idempotent_replay: true`. Reusing the key for a different quote produces 409 `idempotency_conflict`. Keys are scoped to the user and have 8–128 allowed characters. Each quote can create at most one order, enforced by a unique DB index and the write transaction. A new key with an already consumed quote produces 409 `quote_reused`, even if the cart was re-created; a new checkout requires a fresh quote and its explicit `quote_hash` confirmation.

Pending reservations cannot be paid or cancelled at/after `expires_at`. Manual payment, signed webhook, and buyer cancellation return 409 `order_expired`; the expiry and exactly-once restock are committed before that conflict is returned. Before the deadline the normal transition remains available.

## Synthetic payment routes

| Method and path | Behavior |
|---|---|
| `POST /api/payments/test/simulate` | Demo only; owner of a pending test order receives a signed synthetic event |
| `POST /api/payments/test/webhook` | Verifies `X-HOLO-Signature: sha256=<HMAC>` over the exact raw body |

Webhook DTO:

```json
{
  "event_id": "synthetic-event-0001",
  "order_id": 1,
  "amount_cents": 16202,
  "currency": "EUR",
  "status": "paid",
  "provider": "holo-synthetic-test",
  "created_at": "2026-01-01T00:00:00Z"
}
```

`status` also allows `cancelled`. The server verifies signature, event ID and payload hash, order type, exact amount/currency, and pending state. An exact replay returns `{ "received": true, "duplicate": true }`; reuse with different content is rejected. Production disables synthetic checkout, simulation, and webhooks.

## Profile, AI, and Telegram routes

| Method and path | Behavior |
|---|---|
| `GET /api/me/recommendations` | Personalized items when signals exist, otherwise popular items; full product DTOs |
| `PUT /api/me/ai-consent` | `{enabled, retention_days: 1..90}`; disabling deletes signals |
| `DELETE /api/me/ai-data` | Deletes current user's AI events and revokes consent |
| `POST /api/me/ai-events` | `{product_id,event_type: view|search|purchase}`; recorded only with consent |
| `PUT /api/me/telegram-consent` | `{enabled}` for a linked Telegram user |
| `POST /api/telegram/webhook` | Signed bot update; requires `X-Telegram-Bot-Api-Secret-Token`; `/start`, `/orders`, `/help` |

## Merchant routes

All paths below are prefixed with `/api/admin` and require the roles described above.

| Method and path | Purpose |
|---|---|
| `GET /dashboard` | Revenue, counts, recent orders, daily analytics, top products, low stock, AI metrics |
| `GET/POST /categories`; `PATCH /categories/{id}` | Category list/create/revision-aware update |
| `GET/POST /products`; `PATCH /products/{id}` | Catalog list/create/update, including inactive variants for staff |
| `POST /products/{id}/variants`; `PATCH /variants/{id}` | SKU/options/price/stock/active management with expected revisions |
| `GET /orders`; `GET /orders/{id}` | Search, filter, paginate, and view fulfilment details |
| `PATCH /orders/{id}/status` | `pending→paid/cancelled`, `paid→fulfilled`, `fulfilled→shipped` |
| `POST /orders/recover-expired` | Expire and restock due reservations exactly once |
| `GET/POST /shipping-methods`; `PATCH /shipping-methods/{id}` | Owner-controlled countries, price, tax, estimate, active state |
| `POST /import/preview`; `POST /import/apply` | Exact CSV validation; preview hash binds category/product/variant revisions; apply revalidates them in one immediate transaction and rejects reserved SKU reassignment |
| `GET /orders-export` | Maximum 5,000 orders; no customer fields; formula-injection neutralization |
| `GET /audit` | Append-only sanitized audit events |
| `GET/POST /staff`; `PATCH /staff/{id}` | Owner-only staff creation, role change, and session revocation |
| `GET/POST /ai/plans`; `POST /ai/plans/{id}/approve|reject` | Immutable catalog plans and human review |
| `GET /telegram/outbox`; `POST /telegram/outbox/flush` | Outbox inspection and explicitly enabled live delivery |

AI plan creation currently accepts the bounded command form `Improve descriptions for products with fewer than N words`, where N is 1–200. Unsupported commands and empty matches return 422 rather than a hardcoded pretend plan. Approval requires the exact `plan_hash`; revision conflicts roll back all items and approval replay returns 409.
