# Verification results

Follow-up verification on 2027-01-01 with Python 3.12.16, Node.js 24.24.0, Chromium 158.0.8127.0, and Linux x86_64; the earlier candidate baseline is dated 2026-12-31. All application data and credentials in these checks are synthetic. This document distinguishes local evidence from CI and live-service evidence.

## Status summary

| Check | Result |
|---|---|
| Full local API/database/operations/Chromium suite | **Pass: 79 tests** |
| Ruff lint and format | **Pass** |
| Mypy static type checking | **Pass: 28 source files** |
| Python compile and JavaScript syntax | **Pass** |
| Frontend build | **Not required:** native static HTML/CSS/JS is served directly; Node syntax and Chromium smoke pass |
| Installed versions versus both lockfiles | **Pass: 13 runtime, 53 development packages** |
| Production and development dependency audits | **Pass: no known vulnerabilities** |
| Real migration/restart/backup/restore | **Pass** |
| Genuine desktop/mobile/product/admin screenshots | **Pass; regenerated and visually inspected** |
| Representative benchmark | **Pass; method and limits in `PERFORMANCE.md`** |
| Clean-copy install and full test | **Pass: 79 tests; separate clean launch also passed** |
| Standalone CI workflow | YAML syntax parsed successfully; execution still pending |
| Docker image and Compose launch | **Not run locally:** Docker daemon and Compose plugin are unavailable |
| Live external AI | **Not tested against a real provider** |
| Live Telegram delivery | **Not tested against Telegram** |
| Real payment charge/refund | **Not implemented** |
| Independent security/privacy/license audit | **Re-audit required after these fixes; merge/publication remains on HOLD** |

## Reproducible local gate

From the candidate root:

```bash
./holo test -q
.venv/bin/pip-audit -r requirements.lock
.venv/bin/pip-audit -r requirements-dev.lock
.venv/bin/python -m scripts.benchmark --requests 100 --products 250
.venv/bin/python -m scripts.capture_screenshots
```

Selected lines from the local gate output:

```text
All checks passed!
28 files already formatted
Success: no issues found in 28 source files
Lockfile contracts OK: 13 production, 53 development packages
79 passed, 1 warning in 81.13s (0:01:21)
```

Both dependency audits were rerun separately. The full benchmark and screenshots below come from the earlier baseline.

`./holo test -q` runs Ruff check, Ruff format check, `mypy app tests scripts`, Python `compileall`, `node --check` for `api.js`, `store.js`, and `admin.js`, installed lockfile verification, and the complete pytest suite. The sole warning is Starlette's deprecation notice for `httpx` with `starlette.testclient`; it is non-fatal and does not affect the assertions. The browser code uses native static HTML/CSS/JavaScript without a bundler or transpiler, so there is no separate frontend build artifact; Node syntax checks and real Chromium journeys are the applicable build smoke.

## Test obligations

The 79 tests are grouped by distinct obligation rather than inflated duplicates:

- `test_audit_regressions.py`: real demo→production and legacy-provenance startup refusal, demo-account guards, canonical Telegram replay encodings and legacy-upgrade fail-closed behavior, before/exact/after reservation deadlines, persisted expiry after webhook rejection, restart/repeated callbacks, manual/webhook recovery races, single-use quotes with re-created carts/concurrent keys/restart retries, staff write-boundary revocation, and strict external AI JSON/vector validation.
- `test_buyer.py`: catalog/filter/semantic/empty states, registration/CSRF/isolation, server totals/idempotency/history/cancel, quote conflicts, stock/shipping limits.
- `test_admin.py`: roles/revocation, catalog revisions, fulfilment/filter/pagination/shipping/audit, CSV revision binding, stale-stock rejection, atomic reserved-SKU reassignment rollback, safe export, controlled duplicate conflicts.
- `test_inventory_payments.py`: different-user and same-key races, webhook signature/replay/amount/currency/order checks, cancel/expiry/payment races, DB financial invariants.
- `test_telegram_ai.py`: initData signature/expiry/replay/bearer/account switching, bot secret/replay/commands/consent, recommendations/retention/deletion, AI plan integrity/approval/replay, prompt injection, provider bounds/fallback/PII/redirects, fixed-host Telegram adapter.
- `test_operations_security.py`: real migration/restart/backup/restore, failed-backup preservation, body/rate/header/error behavior, cookie/password/production guards, one-time owner CLI on an empty production DB, login-aligned email/password boundaries with successful retry and admin API, SQL injection/tenant isolation, synthetic-payment production ban.
- `test_response_contracts.py`: exact public/auth/catalog/cart/quote/order/payment/admin/AI/Telegram/error DTO keys and internal-field exclusion.
- `test_browser.py`: three real Chromium journeys covering purchase → synthetic payment → merchant fulfilment → AI approval → account switch; retry/quote conflict/webhook replay; asynchronous two-buyer inventory race and real staff-session revocation.

Exact capability-to-test mapping is in [FEATURE-MATRIX](FEATURE-MATRIX.md).

## Clean-copy installation

A clean checkout of the application and tests excluded Git metadata, virtual environments, databases, local configuration, and caches. `./holo test -q` created the virtual environment and installed the development lockfile. Result: **79 passed, 1 warning in 80.66s (0:01:20)**. Both runs used the same externally supplied Chromium headless shell.

In a separate clean copy, `PORT=8765 ./holo up` served `/api/health` and `/api/products` on loopback. Both returned HTTP 200.

## Owner initialization

Seven CLI cases cover a 255-character email, whitespace on the left, right, or both sides of the password, whitespace alone, and password lengths of 9 and 129. Each case checks the rejection reason and absence of an owner. The invalid email also leaves the database file absent.

Each retry uses the same directory and a padded uppercase email. The tests verify normalized email, owner role, login, and authenticated category creation. Accepted boundaries include a 254-character email and passwords of 10 and 128 characters. The 10-character example includes an internal space.

## Performance

A smoke run with 50 synthetic products and 10 requests per route completed successfully. The earlier baseline below used 100 requests per route, 250 synthetic products, three warmups, and a temporary SQLite database. It was not rerun for the backend security fix and is not a new post-fix measurement:

| Route | p50 ms | p95 ms | Mean ms | SQL min/median/max |
|---|---:|---:|---:|---:|
| Keyword filter/sort | 8.091 | 9.017 | 8.205 | 3 / 3 / 3 |
| Semantic search | 27.569 | 31.362 | 28.291 | 3 / 3 / 3 |

Static HTML/CSS/JS/SVG bundle: **97,409 bytes** before HTTP compression. Machine-readable evidence and the source-tree hash are in `performance.json`; methodology and limitations are in [PERFORMANCE](PERFORMANCE.md). This is not a production capacity or external-provider benchmark.

## Genuine UI evidence

`scripts/capture_screenshots.py` starts an isolated loopback Uvicorn server, creates a real synthetic order through the API, and uses Chromium. Capture waits for a ready selector, loaded images, no visible loading indicator, and no horizontal overflow.

- `screenshots/storefront-desktop.png`: complete catalog and filters.
- `screenshots/storefront-mobile.png`: 390-pixel mobile layout without horizontal overflow.
- `screenshots/product-desktop.png`: fully loaded variant/price/stock form and three recommendations; an earlier loading-state capture was rejected and regenerated.
- `screenshots/admin-desktop.png`: real owner analytics from the synthetic order; footer readability was corrected and rechecked.

All four final images were visually inspected for clipping, overlap, broken images, placeholder/loading content, and unreadable text.

## CI and container boundaries

`.github/workflows/ci.yml` is standalone when the candidate is the repository root. It installs the exact development lockfile, installs Chromium, runs the full gate and both audits, executes a benchmark smoke, performs a one-command launch smoke, and has separate Docker build/Compose config/launch jobs.

Both the standalone workflow and the repository-level workflow invoking the same candidate commands were parsed successfully with PyYAML 6.0.5; `bash -n holo` and `git diff --check` also passed. The workflows had not executed at the initial local report. A CI run must be reported from its own logs; local success is not represented as CI success. The local environment returned:

```text
ERROR: failed to connect to the docker API at unix:///var/run/docker.sock
Docker: unknown command: docker compose
```

Therefore Docker/Compose is **untested locally**, not claimed as passing. Compose publishes only to `127.0.0.1:8000`; the Dockerfile's container-internal listener is not a public ingress configuration.

## Export and license review

The candidate has 71 UTF-8 files and four PNG images. The release check found no missing local Markdown targets, private project links, common token or private-key signatures, or sensitive database, backup, and key filenames. Literal email domains are reserved examples or test domains. Repeat the check on the exact export before publishing. Pattern matching alone cannot establish provenance or rule out every secret.

The exact runtime/development package license inventory is in [THIRD-PARTY](THIRD-PARTY.md). Clean-room and synthetic-content notices are in `NOTICE.md`; original candidate code/content/artwork use `LICENSE` (MIT). No historical source file, prototype image, customer record, credential, environment file, database dump, or generated dependency is intentionally included.

## Explicit untested and excluded paths

- External AI provider behavior is mock-verified only; no live provider call or production readiness claim.
- Telegram initData/bot/outbox behavior is tested synthetically; live delivery is untested and requires exactly one flusher.
- No real payment adapter, charge, or refund exists. Manual/offline fulfilment requires an operator.
- Docker/Compose requires CI or a Docker-enabled environment for execution evidence. The Python base image tag is not digest-pinned; production supply-chain review must pin and scan it.
- Multi-replica rate limiting, multi-writer SQLite, multi-tenancy, PostgreSQL/pgvector, and neural vector search are outside this candidate.
- Independent audit and explicit owner approval are required before publication. Local tests and self-review do not replace that gate.
