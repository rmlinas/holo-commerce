# Architecture and scope

## Design decision

HOLO Commerce is a single-merchant, single-node application built around one FastAPI service and two same-origin browser SPAs. It replaces duplicated backend/admin variants with one set of contracts and one design system.

The simpler alternative to PostgreSQL/pgvector is deliberate:

- Parameterized `sqlite3` connections use foreign keys, WAL, busy timeouts, and `BEGIN IMMEDIATE` for writes.
- Conditional stock updates, unique idempotency keys, immutable snapshots, and integrity triggers protect financial and inventory invariants.
- SQLite's online backup API provides consistent backup/restore without another service.
- Offline semantic vectors are computed from current product text at query time and ranked by exact cosine similarity. They are not stored in pgvector and are not represented as neural embeddings.
- One command installs the locked dependencies and starts the complete application without a broker, worker, cache, or database server.

Recommended operating limits are one writer, one application replica, up to 10,000 active products, and low-to-moderate order volume. These are design limits, not benchmark-certified maximums. Multi-tenant, multi-writer, high-volume, or neural vector search deployments need a separately tested PostgreSQL/pgvector adapter, which is not included.

## Request boundaries

The browser never authors prices, tax, stock, roles, or order totals. The API builds a quote from current database rows, stores its canonical payload and SHA-256 hash, then recomputes and compares it during order creation. A unique quote ID permits one order while the existing user/idempotency key preserves same-payload retries. Order items, stock reservation, idempotency state, and audit records share one immediate transaction.

Payment callbacks verify HMAC, event ID replay, order, amount, currency, deadline, and allowed state transitions. Manual payment, webhook, and cancellation use one captured time point; due expiry/restock commits before an `order_expired` conflict. Synthetic checkout and webhook routes are forbidden in production; the buyer simulator is available only in isolated demo mode. Persistent DB provenance prevents a demo data directory from becoming production through configuration alone.

Passwords use PBKDF2-HMAC-SHA256 with random salts. Random session tokens are stored only as SHA-256 hashes and expire. Disabling a user or changing staff access revokes all target sessions. Cookie mutations require a per-session CSRF token. Telegram Mini App can instead keep its bearer token in memory because third-party iframe cookies are not reliable.

## Components

| Path | Responsibility |
|---|---|
| `app/main.py` | App factory, middleware, security headers, rate/body limits, error contracts, static UI, startup retention |
| `app/core.py` | Configuration, DB connections/migrations/backup, password/session primitives, shared DTO helpers |
| `app/auth.py` | Web registration/login/session contracts |
| `app/catalog.py` | Buyer catalog, filtering, semantic ranking integration, allowlisted product DTOs |
| `app/cart.py` | User-scoped persistent cart |
| `app/commerce.py` | Quotes, orders, inventory reservation/recovery, synthetic payments |
| `app/admin.py` | Merchant catalog, orders, shipping, import/export, staff, audit, analytics |
| `app/ai.py` | Offline vectors, recommendations, consent, provider adapter, immutable approval plans |
| `app/telegram.py` | initData verification, bot updates, notification outbox and optional live adapter |
| `migrations/` | Versioned transactional schema and integrity triggers |
| `static/` | Buyer and merchant SPAs plus original synthetic SVG assets |
| `tests/` | API, concurrency, security, operations, and real Chromium journeys |
| `scripts/` | Lock checks, benchmarks, and genuine screenshot capture |

## AI trust boundary

Offline search uses deterministic token/synonym hashing into 256 normalized dimensions. It is lexical-semantic fallback behavior, not a claim of neural understanding. Offline ranking evaluates all active products; the optional external embedding adapter evaluates at most 100 items with a 32 KB request budget, 1 MB response cap, five-second timeout, exact HTTPS host allowlist, public-IP checks, redirect rejection, and email-address payload blocking.

Catalog text and provider output are untrusted data. Mutation plans allow only `update_product_description`, contain at most five actual catalog items, store before/after hashes and expected revisions, and require staff approval. Plan content is immutable at the database level and approval is single-use.

## Data retention

Startup removes expired sessions and Telegram replay records, unused expired quotes, AI events beyond each user's 1–90 day retention, and sent/failed Telegram outbox entries older than 30 days. Pending outbox entries and order/address records are not automatically erased. Operators must define lawful order retention and protect backups containing personal data.
