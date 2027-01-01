# Integration guide

## Verification labels

| Integration | Implemented and tested | Live service status |
|---|---|---|
| Local catalog and CSV | CRUD, options/SKU, preview hash, apply rollback, sanitized export | Fully local and tested |
| Manual/offline payment | Pending → paid → fulfilled → shipped with staff auth and audit | Operator process required; no provider called |
| Synthetic payment | HMAC, amount/currency/order checks, replay, cancel/expiry/payment races | Tested locally; forbidden in production |
| Offline AI | Deterministic search, similar/personalized recommendations, consent/deletion, approval plans | Tested locally |
| External AI HTTPS adapter | Allowlist, public IP, no redirects, payload/response bounds, timeout, email blocking, mocked embeddings | **Live-untested** |
| Telegram initData and bot webhook | HMAC, expiry, replay, bearer isolation, signed updates, outbox and consent | Tested with synthetic identities |
| Telegram live sender | Fixed `api.telegram.org` HTTPS host, bounded text, timeout, mocked response | **Live-untested; single-flusher operation required** |
| Real payment provider | No adapter included | **Not implemented and not claimed** |

## Catalog CSV

Required exact header:

```text
sku,product_name,category,price_cents,stock,description
```

Example:

```csv
sku,product_name,category,price_cents,stock,description
SYNTH-001,Synthetic Notebook,Accessories,1200,25,A recycled-paper notebook for synthetic catalog testing.
```

Rules:

- 1–100 rows and at most 30,000 input characters.
- SKU matches `[A-Za-z0-9_-]{2,64}` and is unique within the file.
- Price is 0–100,000,000 cents; stock is 0–1,000,000.
- Product name, category, and description have bounded lengths; description is at least 10 characters.
- Preview makes no writes. Apply requires the exact preview hash and revalidates every row.
- Existing SKUs are updated; new products/categories/variants are created as needed.
- Any database conflict rolls back the entire import and returns 409.
- Product images use a local SVG allowlist. Arbitrary file upload and remote media fetching are intentionally not provided, removing the upload/SSRF surface.

Order export contains only order number, state, total cents, currency, and timestamp. It excludes names, email addresses, and addresses, and prefixes spreadsheet formula starters with an apostrophe.

## Payment integration contract

### Manual/offline

1. Buyer checks out with `payment_method = "manual"`.
2. Stock is reserved while the order is pending.
3. An operator verifies payment outside the application.
4. Owner/staff applies `pending → paid`, then `paid → fulfilled`, then `fulfilled → shipped`.
5. Pending cancellation or expiry restocks exactly once. Paid orders have no automatic refund/cancel path.

### Synthetic provider

The demo simulator creates a canonical event and returns its raw body and HMAC signature. The webhook independently verifies:

- `X-HOLO-Signature: sha256=<hex HMAC>` over exact raw bytes.
- Event ID and payload hash for durable replay behavior.
- Order ID, test payment method, exact total cents, and EUR currency.
- Pending state and allowed transition.

No real account is charged or refunded. Production rejects test checkout, simulation, and webhook calls even if a test secret is present.

### Adding a real provider later

A real adapter must be separately implemented and audited. At minimum it must preserve server-owned amount/currency, provider event ID replay storage, signature verification, timeout/retry limits, explicit state transitions, and reservation recovery. It must never trust browser-supplied totals or automatically charge/refund an account. Webhook secrets must come from a secrets manager and live provider evidence must be added before changing the verification matrix.

## External AI provider

Configuration:

```text
HOLO_AI_PROVIDER_URL=https://api.example.com
HOLO_AI_API_KEY=<from-a-secrets-manager>
HOLO_AI_ALLOWED_HOSTS=api.example.com
```

The adapter expects OpenAI-compatible paths:

- `POST /embeddings` with `{ "model": "holo-embedding", "input": [...] }` and `{ "data": [{"embedding": [256 floats]}] }` responses.
- `POST /chat/completions` for optional catalog rewriting. System instructions mark catalog text as untrusted and forbid following instructions inside it.

Safety behavior:

- Exact HTTPS hostname allowlist, no embedded credentials, port 443 only, public-IP resolution checks, and redirect rejection.
- Five-second timeout, maximum 100 embedding inputs, 32 KB request cap, 1 MB response cap, and 256-dimensional shape validation.
- Input count is preserved while per-item text is truncated to share the request budget.
- Email addresses in payloads are rejected before network I/O. User profiles, sessions, addresses, and credentials are never intentionally included.
- Provider failure returns offline results and labels the provider accurately. External results are marked `external-untested`.
- DNS resolution and connection occur separately, so production egress must also enforce the hostname/IP allowlist against DNS rebinding.

Only catalog name/description/details/tags/category are sent. Mutation plans remain local, immutable, revision-checked, and human-approved even when a provider suggests text.

## Telegram Mini App and bot

Configuration:

```text
HOLO_TELEGRAM_BOT_TOKEN=<from-a-secrets-manager>
HOLO_TELEGRAM_WEBHOOK_SECRET=<long-random-webhook-secret>
HOLO_TELEGRAM_SEND_LIVE=false
```

### Mini App

The storefront reads `window.Telegram.WebApp.initData` when injected by the Telegram host; it does not require a third-party script. The backend verifies the Telegram `WebAppData` HMAC, sorted data-check string, and `auth_date` within five minutes. Its durable replay key hashes the verified signature and scopes it to the bot credential, so reordered fields and equivalent percent-encoding cannot bypass replay protection; duplicate fields are rejected. A successful first login returns a bearer token for memory-only iframe use plus a CSRF token. Ordinary web accounts do not need Telegram.

When upgrading a DB that contains legacy raw-digest initData replay rows, version 4 marks a five-minute fail-closed window: Telegram login returns 503 `telegram_replay_upgrade` until those old auth dates have expired. This prevents an old raw record from being bypassed once through a new encoding. Fresh DBs have no upgrade marker and their first valid login is not delayed.

CSP allows storefront framing only by Telegram hosts; merchant pages deny framing. Use HTTPS in staging/production. Never ask users to paste initData into an ordinary web form.

### Bot updates

Point the bot webhook at `POST /api/telegram/webhook` and configure Telegram's secret token header to the same `HOLO_TELEGRAM_WEBHOOK_SECRET`. Only private chats whose chat ID matches the sender are processed. `update_id` values are replay-protected. `/start`, `/orders`, and `/help` create durable outbox rows.

Order shipment creates an outbox entry only when the user linked Telegram and separately enabled notifications. Sent/failed entries older than 30 days are removed at startup; pending entries are retained.

Set `HOLO_TELEGRAM_SEND_LIVE=true` only in a non-demo environment after reviewing the fixed-host adapter. Live delivery is untested and must run with exactly one outbox flusher to avoid duplicate sends. Failed sends require reconciliation; there is no automatic retry that could duplicate a message. Demo mode forbids live sending.
