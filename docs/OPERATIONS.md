# Operations guide

## Local setup from a clean checkout

Requirements: Python 3.12. Node.js is needed only for JavaScript syntax checks. No `.env`, existing database, or global package is required.

```bash
./holo up
```

The launcher creates `.venv`, installs exact packages from `requirements.lock`, applies all migrations, and listens on `127.0.0.1:8000`. Development mode seeds only synthetic accounts/catalog/shipping data. Stop with Ctrl+C. Data remains in `.data` and is ignored by Git.

Useful commands:

```bash
./holo check                 # Integrity, migration version, product/order counts
./holo migrate               # Apply pending migrations and demo seed when enabled
./holo init-owner            # One-time production owner creation with interactive secret prompt
./holo backup                # Timestamped online backup under .data/backups
./holo benchmark             # Synthetic query/latency/SQL/bundle evidence
./holo screenshots           # Start isolated app and capture real UI images
./holo test                  # Lock check, Ruff, compile, JS syntax, all pytest tests
```

For browser tests on a new machine:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.lock
.venv/bin/playwright install --with-deps chromium
./holo test
```

## Configuration

Configuration is read from environment variables, never from committed credentials. `.env.example` documents names and safe placeholders only.

| Variable | Meaning | Production requirement |
|---|---|---|
| `HOLO_ENV` | `development`, `test`, `staging`, or `production` | `production` |
| `HOLO_DEMO_MODE` | Synthetic seed/demo simulator | Must be `false` |
| `HOLO_DATA_DIR` | Persistent DB/secret directory | Durable, access-controlled volume |
| `HOLO_SECRET_KEY` | Application secret | Required, at least 32 characters; use a secrets manager |
| `HOLO_SESSION_HOURS` | Session lifetime, 1–168 | Review business risk |
| `HOLO_QUOTE_MINUTES` | Quote lifetime, 1–1440 | Review checkout flow |
| `HOLO_RESERVATION_MINUTES` | Stock reservation lifetime, 1–10080 | Review inventory policy |
| `HOLO_TELEGRAM_BOT_TOKEN` | Telegram bot credential | Only from a secrets manager |
| `HOLO_TELEGRAM_WEBHOOK_SECRET` | Bot update shared secret | Long random value |
| `HOLO_TELEGRAM_SEND_LIVE` | Optional fixed-host sender | `false` until separately tested; never with demo |
| `HOLO_PAYMENTS_TEST_SECRET` | Non-production synthetic webhook secret | Ignored/forbidden in production |
| `HOLO_AI_PROVIDER_URL` | Optional OpenAI-compatible HTTPS base | Exact allowlisted host |
| `HOLO_AI_API_KEY` | External AI credential | Only from a secrets manager |
| `HOLO_AI_ALLOWED_HOSTS` | Comma-separated exact AI hosts | Required with external AI |

Unknown environment names, production demo mode, live Telegram in demo mode, out-of-range lifetimes, database-mode mismatches, and missing database provenance fail startup.

## Migrations and restart

Migration files are named `NNN_description.sql` and recorded in `schema_migrations`. Each new migration runs in an immediate transaction. Startup is idempotent: applied versions are skipped and demo seed uses insert-if-missing behavior rather than resetting data.

Current schema version: **4**. Version 3 added order/line-total triggers, immutable order item snapshots, payment event immutability, and quote immutability. Version 4 adds persistent database-mode provenance and a unique `orders.quote_id` index.

A fresh database records `demo` or `production` in `app_metadata` during initialization. Starting that database in the other mode refuses startup. Non-demo startup also rejects every documented demo account. An existing pre-provenance database with users fails closed until an explicit controlled migration establishes its mode; do not switch an existing demo DB to production by changing only environment variables. Use a fresh initialized production DB or a separately reviewed migration that removes demo accounts/sessions and establishes production provenance.

If legacy raw-digest Telegram initData replay rows exist, version 4 also records an upgrade timestamp. Telegram login returns 503 `telegram_replay_upgrade` for five minutes while those old auth dates expire, preventing a one-time replay through a new encoding. Fresh DBs have no marker and are not delayed.

```bash
./holo migrate
./holo check
# Restart the application and run ./holo check again
```

The operations test creates an order, verifies versions `[1,2,3,4]`, restarts the app, and reads the same order after a new login. Separate regressions cover a real demo→production restart, legacy DBs without provenance, and demo accounts inserted into a non-demo DB.

## One-time production owner initialization

Run this once in an interactive terminal **before accepting traffic**. Use a fresh, access-controlled data directory. Supply `HOLO_SECRET_KEY` through your secrets manager (at least 32 characters). Set the same environment and directory for the running service.

```bash
export HOLO_ENV=production
export HOLO_DEMO_MODE=false
export HOLO_DATA_DIR=/var/lib/holo-commerce
./holo init-owner --email owner@example.com --name "Production Owner"
```

Replace the example address and directory with your own. The service account needs write access to the directory. Enter the password twice at the hidden prompts. There is no default password, password argument, password environment variable, or HTTP bootstrap endpoint.

| Input | Accepted values |
|---|---|
| Email | The CLI trims and lowercases the address before checking its format and 3–254 character length. Demo addresses are forbidden. |
| Name | 1–80 characters after trimming. |
| Password | 10–128 characters. Internal spaces are preserved. Leading, trailing, and whitespace-only input is rejected. The confirmation must match exactly. |

An invalid email fails before migrations. A rejected password may leave a migrated database with no users. Correct the input and rerun the command in the same directory. Keep the existing database in place.

On success the command prints the owner ID. Sign in at `/admin` over HTTPS using the normalized email and the password you entered. The CLI checks for an empty users table before prompting and again in the write transaction. If a user already exists, the command refuses to create another owner. It cannot reset a password.

## Backup

```bash
./holo backup
# Or choose a path:
./holo backup .data/backups/before-upgrade.backup
```

Backup uses SQLite's online backup API while the app can run. It writes a temporary file, checks `PRAGMA integrity_check`, and atomically renames the result. A failed backup does not replace an earlier good backup.

Backups contain orders, addresses, sessions hashes, Telegram IDs, and audit data. Encrypt them, restrict access, and define retention. Do not commit them or publish them with the candidate.

## Restore

Stop all application writers first:

```bash
# Stop ./holo up or the container
./holo restore .data/backups/before-upgrade.backup --yes
./holo check
./holo up
```

Restore validates the source, integrity, and migration history; writes a temporary DB; atomically replaces the live file only after validation; and removes stale WAL/SHM files. Source and destination must differ. A failed restore leaves the existing DB in place and removes the temporary file. The `--yes` flag is intentional friction for a destructive local operation.

Test evidence covers backup → mutate → restore → original state, restart, invalid backup preservation, and same-path rejection.

## Optional container operation

Requires Docker Engine and Compose plugin:

```bash
./holo container
./holo logs
./holo down
```

Compose is development-only and publishes to loopback. Its named volume persists `/data`. The local verification environment had no daemon/plugin; see `docs/VERIFICATION.md` for the exact untested boundary and the standalone CI container job.

## Monitoring and logs

- `GET /api/health` returns `status`, DB integrity, migration version, and demo flag. Alert on non-OK integrity or unexpected migration version.
- `./holo check` provides local integrity and row counts without credentials.
- The app does not log request bodies, initData, tokens, payment payloads, or customer addresses. Keep it that way when adding reverse-proxy logs.
- Audit UI exposes sanitized action/entity/revision events to authorized staff. Audit records are append-only at DB level.
- Monitor pending order count, low-stock variants, pending AI plans, and pending/failed Telegram outbox entries in merchant analytics/outbox screens.

## Production checklist

1. Obtain an independent security/privacy audit and explicit owner approval.
2. Use `HOLO_ENV=production`, `HOLO_DEMO_MODE=false`, a secrets-manager value for `HOLO_SECRET_KEY`, and a durable access-controlled data volume.
3. Terminate HTTPS at a reviewed reverse proxy; restrict admin access and preserve client IP rate-limit integrity.
4. Start with a fresh non-demo data directory and create the first owner with `./holo init-owner`; never reuse a demo DB or bootstrap over HTTP. Create additional staff through the authenticated, audited admin process. Known demo passwords and demo provenance must never work in production.
5. Keep synthetic payments disabled. Implement and separately audit any real payment adapter before enabling it.
6. Keep external AI and Telegram live delivery disabled until their live contracts, egress, and failure behavior are tested.
7. Test migration, restart, backup, restore, recovery, and rollback on a synthetic copy of the target infrastructure.
8. Encrypt backups, define order/address/outbox retention, and document incident response and revocation procedures.
9. Run both dependency audits, all API/browser tests, clean install, and container smoke in CI.
10. Do not publish development history or non-public audit material. Public export requires a separately approved clean root commit and tree-identity check.
