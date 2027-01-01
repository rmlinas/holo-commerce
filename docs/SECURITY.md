# Security and threat model

## Scope and assets

Assets include buyer accounts and sessions, staff roles, catalog/prices/stock, cart and address data, order/payment state, Telegram identities, AI signals, audit records, and backups. The application is single-tenant and single-writer. It does not claim to defend a multi-replica or multi-tenant deployment without additional controls.

## Threat coverage

| Threat | Controls and evidence |
|---|---|
| Client manipulates price, total, stock, or role | Server-owned integer-cent calculations, allowlisted inputs/outputs, role checks on every sensitive route, DB total/line-total triggers |
| Overselling and duplicate orders | `BEGIN IMMEDIATE`, conditional `stock>=quantity` updates, unique user/idempotency key and unique quote ID, concurrent API and Chromium tests |
| Quote tampering and replay | Canonical quote hash, expiry, user scope, recomputation at order creation, immutable quote trigger, single-use quote index |
| Payment forgery/replay/races | HMAC over raw body, event ID/hash, amount/currency/order checks, durable events, deadline checks, committed exactly-once expiry/restock, conditional transitions, race tests |
| Session theft/fixation/account mixing | Random tokens stored as hashes, expiry, old-session revocation on login, user-scoped queries, bearer isolation and account-switch browser test |
| Staff access after revocation | Active/role checks on each request and again inside write transactions, deletion of all target sessions; boundary and browser revoke tests |
| CSRF and cross-origin reads | Same-origin API, no permissive CORS, `SameSite=Strict` cookies, per-session CSRF on mutations, CSP/connect constraints |
| SQL injection | Parameterized values; dynamic SQL contains only server-selected clauses/placeholders; injection tests |
| XSS and clickjacking | Contextual output escaping, no inline scripts/styles, restrictive CSP, admin `X-Frame-Options: DENY`, Telegram-only storefront frame allowlist |
| Brute force and oversized bodies | Per-IP in-memory auth/API limits, 65,536-byte request cap, bounded field/array/CSV sizes, 429/413 tests |
| SSRF and malicious media | No arbitrary upload or remote media proxy; local image allowlist. AI requires exact HTTPS allowlist, public IPs, no redirects; Telegram uses a fixed HTTPS host |
| Prompt injection and autonomous AI actions | Catalog/provider text treated as untrusted data, fixed action allowlist, immutable plans, expected revisions, human approval, replay tests |
| Privacy leakage | Opt-in AI events, 1–90 day retention, deletion endpoint, no profile data intentionally sent to providers, email payload blocking, sanitized exports/audit details |
| Backup corruption or unsafe restore | Online backup, integrity/migration checks, temporary file plus atomic replace, failed-restore preservation tests |
| Audit tampering | Append-only triggers, allowlisted details, mutations and audit in the same transaction where applicable |

## Authentication and sessions

- Passwords: PBKDF2-HMAC-SHA256, 310,000 rounds, random 16-byte salt, constant-time verification.
- Sessions: 256-bit random tokens, SHA-256 hashes in DB, configurable 1–168 hour expiry,HttpOnly and `SameSite=Strict` cookies.
- Staging/production require Secure cookies and a secret of at least 32 characters. Local development can generate a mode-0600 secret file.
- Login revokes the presented old token. Staff role/active changes delete every target session.
- Telegram bearer tokens are returned only by Telegram login for Mini App memory use. They remain revocable DB sessions and still require CSRF on mutations.

Database initialization records persistent demo/production provenance. A mode mismatch, documented demo account in a non-demo DB, or existing user DB without provenance refuses startup. Demo sessions therefore cannot become production sessions by changing only environment variables; production requires a fresh DB or an explicit controlled migration.

## Authorization model

`customer` can access only its own commerce data. `viewer` has read-only merchant access. `staff` can mutate catalog, orders, and AI plans. `owner` additionally manages shipping and staff. The UI hides unavailable actions, but the API is the authoritative boundary. Another user's order returns 404 rather than leaking existence.

## Payment boundaries

Manual payment is an operator verification flow, not a charge. Synthetic payment is isolated test software and is forbidden in production. The buyer simulator works only in demo mode, so a staging buyer cannot mint a valid webhook for themselves. No real charge/refund adapter or production payment readiness is claimed.

## AI and privacy boundaries

Similar-item search works without a profile. View/search/purchase signals require explicit consent and are deleted when consent is revoked. Retention is selectable from 1 to 90 days and enforced on event writes and startup. `DELETE /api/me/ai-data` removes the current user's events.

External AI receives only bounded catalog fields. Email addresses are blocked, and user profiles, addresses, sessions, and credentials are not intentionally forwarded. Requests and responses are size-bounded UTF-8 JSON; non-finite JSON numbers are rejected, and every embedding member must be a finite numeric value rather than a string, boolean, null, NaN, or infinity. Provider output cannot execute tools. Only description updates are allowed, at most five items per plan, with before/after hashes, expected revisions, staff approval, and single-use status transitions.

Order addresses and order history are not automatically erased because merchants may have legal retention obligations. Operators must configure lawful retention and deletion procedures. Backups can contain personal data and must be encrypted and access-controlled.

## Infrastructure limits

- Rate limits are per process and per direct client IP. Spoofed forwarding headers are not trusted. Multi-replica deployments need a shared limiter and a trusted proxy design.
- SQLite permits one writer. Do not run multiple application replicas against the same database.
- Loopback HTTP is suitable only for local use. Production needs HTTPS at a correctly configured reverse proxy, secure cookies, HSTS after validation, and restricted admin network access where appropriate.
- HSTS is emitted in staging/production without `includeSubDomains`; operators must still validate their own domain policy.
- No arbitrary upload or remote media proxy is included. Adding either requires a new SSRF/content-type/size/malware review.
- External AI DNS validation and connection are separate; enforce egress allowlists to reduce DNS-rebinding risk.
- Live Telegram sending requires one flusher. Failed sends need reconciliation rather than blind retries.

## Reporting and verification

Run `./holo test`, both `pip-audit` commands, and the clean-launch smoke in `docs/VERIFICATION.md`. Security-sensitive changes require new distinct obligation tests, not only coverage counts. Independent audit and explicit owner approval remain required before any public release.
