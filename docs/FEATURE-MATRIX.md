# Feature and evidence matrix

Status meanings:

- **Verified:** implemented in the candidate and exercised by the named local automated test or real browser journey.
- **Mock-verified:** the local contract and failure guards are tested, but the real external service has not been contacted.
- **Not included:** deliberately outside this candidate; no readiness claim is made.

All tests are under `tests/`; run them with `./holo test`. Exact final results and environment limits are in [VERIFICATION](VERIFICATION.md).

## 1. Buyer storefront and checkout

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Responsive, keyboard-accessible storefront | Verified | `static/index.html`, `static/store.js`, `static/styles.css` | `test_browser_full_purchase_merchant_ai_and_account_switch`; mobile overflow assertion; four genuine images in `docs/screenshots/` |
| Loading, empty, error, and retry UX | Verified | `static/api.js`, `static/store.js` | Browser journeys plus `test_catalog_filter_sort_semantic_and_empty_results` |
| Category, keyword search, price filter, sort, pagination | Verified | `app/catalog.py` | `test_catalog_filter_sort_semantic_and_empty_results`; `test_public_auth_and_catalog_response_contracts` |
| Offline semantic search | Verified | `app/ai.py`, `app/catalog.py` | `test_catalog_filter_sort_semantic_and_empty_results`; `test_semantic_recommendations_consent_retention_and_deletion`; `scripts/benchmark.py` |
| Product options, SKU variants, stock states | Verified | `app/catalog.py`, `static/store.js` | `test_catalog_crud_revisions_and_inactive_variant_visibility`; browser purchase journey |
| Persistent user-scoped cart and limits | Verified | `app/cart.py` | `test_server_totals_idempotent_retry_history_and_cancel_restocks`; `test_empty_cart_stock_and_shipping_limits`; `test_cart_quote_order_payment_and_error_contracts` |
| Server-owned prices, shipping, synthetic tax, totals | Verified | `app/commerce.py`, `migrations/003_financial_integrity.sql` | `test_server_totals_idempotent_retry_history_and_cancel_restocks`; `test_database_rejects_financial_mutation_and_negative_stock` |
| Versioned checkout quote and conflict detection | Verified | `app/commerce.py`, single-use quote index | `test_quote_conflict_requotes_current_server_price`; `test_old_quote_cannot_create_second_order_with_new_key`; `test_browser_retries_quote_conflict_and_webhook_replay` |
| Idempotent atomic order creation | Verified | `app/commerce.py`, unique `(user_id,idempotency_key)` and `quote_id` | `test_same_idempotency_key_race_creates_one_order`; `test_concurrent_new_keys_cannot_consume_one_quote_twice`; browser retry journey |
| Transactional inventory and no oversell | Verified | Conditional stock update inside `BEGIN IMMEDIATE` | `test_concurrentdifferent_users_cannot_oversell`; `test_browser_concurrent_inventory_and_role_revoke` |
| Order history, detail, state, cancellation | Verified | `app/commerce.py`, `static/store.js` | `test_server_totals_idempotent_retry_history_and_cancel_restocks`; `test_registration_validation_csrf_and_account_isolation` |
| Reservation expiry and exactly-once recovery | Verified | `app/commerce.py`, one-time deadline capture and committed expiry | Before/exact/after deadline tests for manual/webhook/cancel; `test_due_payment_and_recovery_race_expires_and_restocks_once`; `test_cancel_and_expiry_recovery_race_restores_exactly_once` |
| Account switching and tenant isolation | Verified | `app/auth.py`, user-scoped queries | `test_telegram_signature_expiry_replay_bearer_and_account_switch`; browser account-switch journey; `test_sql_injection_is_data_and_tenant_isolation` |
| Telegram Mini App authentication | Verified locally | `app/telegram.py`, `static/store.js`, bot-scoped verified-signature replay hash and legacy upgrade guard | `test_telegram_signature_expiry_replay_bearer_and_account_switch`; `test_telegram_replay_uses_verified_signature_not_raw_encoding`; `test_legacy_telegram_replay_migration_fails_closed`; `test_telegram_identity_and_ai_privacy_response_contracts` |
| Ordinary web usage without Telegram | Verified | `app/auth.py`, `static/index.html` | All buyer browser journeys use ordinary synthetic web accounts |

## 2. Merchant administration

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Authenticated owner/staff/viewer roles | Verified | `app/auth.py`, `app/admin.py`, `static/admin.html`, `static/admin.js` | `test_roles_revoke_and_sensitive_routes` |
| Immediate staff/session revocation | Verified | Active/role checks inside write transactions plus session deletion | `test_staff_revocation_is_checked_inside_order_write`; `test_roles_revoke_and_sensitive_routes`; `test_browser_concurrent_inventory_and_role_revoke` |
| Category and product CRUD with revisions | Verified | `app/admin.py`, merchant Catalog UI | `test_catalog_crud_revisions_and_inactive_variant_visibility`; `test_duplicate_slugs_are_controlled_conflicts` |
| Options, SKU, price, stock, low-stock threshold | Verified | Shared allowlisted variant DTO and revision-checked mutations | `test_catalog_crud_revisions_and_inactive_variant_visibility`; `test_admin_ai_telegram_and_export_response_contracts` |
| Order search, filter, pagination, detail | Verified | `app/admin.py`, merchant Orders UI | `test_order_fulfilment_filter_pagination_shipping_and_audit_append_only`; browser merchant journey |
| Fulfilment state machine | Verified | `pending→paid→fulfilled→shipped`; `pending→cancelled` | `test_order_fulfilment_filter_pagination_shipping_and_audit_append_only`; browser fulfilment journey |
| Shipping countries, price, tax, estimate, active state | Verified | `app/admin.py`, merchant Shipping UI | `test_order_fulfilment_filter_pagination_shipping_and_audit_append_only`; `test_empty_cart_stock_and_shipping_limits` |
| Transactional CSV preview/apply | Verified | Exact parser, CSV plus category/product/variant revision hash, one immediate transaction, reserved SKU move guard | `test_import_preview_apply_hash_and_transactional_rollback`; `test_import_preview_revision_rejects_stale_stock_and_cancel_restores_unit`; `test_import_apply_is_atomic_and_rejects_reserved_sku_reassignment` |
| Sanitized order CSV export | Verified | Five-column allowlist and formula neutralization | `test_export_excludes_customer_data_and_neutralizes_formulas` |
| Append-only sanitized audit trail | Verified | `app/core.py`, `app/admin.py`, DB triggers | `test_order_fulfilment_filter_pagination_shipping_and_audit_append_only`; `test_admin_ai_telegram_and_export_response_contracts` |
| Commerce/AI analytics | Verified | `app/admin.py`, merchant Analytics UI | Browser merchant journey; `test_admin_ai_telegram_and_export_response_contracts`; genuine `admin-desktop.png` |
| Strict, consistent response DTOs | Verified | Allowlisted serializers in `app/catalog.py`, `app/commerce.py`, `app/admin.py`, `app/core.py` | All four tests in `tests/test_response_contracts.py` assert exact keys and exclude internal fields |

## 3. Payments

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Manual/offline payment verification | Verified locally | Manual quote/order plus staff `pending→paid` transition with deadline guard | `test_order_fulfilment_filter_pagination_shipping_and_audit_append_only`; `test_manual_payment_enforces_expiry_deadline` |
| Isolated synthetic checkout and simulator | Verified | `app/commerce.py`; demo-only buyer simulator | `test_webhook_signature_replay_amount_currency_and_order_checks`; browser payment journey |
| Signed webhook with amount/currency/order checks | Verified | Raw-body HMAC and server-owned order comparison | `test_webhook_signature_replay_amount_currency_and_order_checks` |
| Durable webhook replay prevention | Verified | Immutable `payment_events` event ID and payload hash | `test_webhook_signature_replay_amount_currency_and_order_checks`; browser webhook replay |
| Payment/cancel/expiry race safety | Verified | Conditional transitions, committed expiry, and exactly-once restock | `test_due_payment_and_recovery_race_expires_and_restocks_once`; `test_cancel_and_expiry_recovery_race_restores_exactly_once`; `test_payment_and_cancel_race_preserves_financial_invariants` |
| Production synthetic-payment ban | Verified | Environment and route guards | `test_production_disables_synthetic_payment_and_invalid_environment`; `test_cookie_password_and_production_demo_guards` |
| Real charge/refund provider | **Not included** | No real provider adapter or account credentials | [INTEGRATIONS](INTEGRATIONS.md) defines a future contract; no live processing claim |

## 4. AI, recommendations, and privacy

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Deterministic offline embeddings and similar items | Verified | Normalized 256-dimensional vectors and exact cosine ranking | `test_semantic_recommendations_consent_retention_and_deletion`; product screenshot |
| Personalized recommendations | Verified | Opt-in view/search/purchase signals with popular fallback | `test_semantic_recommendations_consent_retention_and_deletion`; `test_telegram_identity_and_ai_privacy_response_contracts` |
| Consent, retention, and deletion | Verified | 1–90 day retention, startup cleanup, deletion endpoint | `test_semantic_recommendations_consent_retention_and_deletion` |
| Data-derived catalog assistance | Verified | Current catalog rows produce actual before/after description proposals | `test_ai_plan_approval_immutability_revision_conflict_and_replay`; browser AI approval |
| Immutable human-approved mutation plan | Verified | Allowed action, item hashes, expected revisions, single-use approval | `test_ai_plan_approval_immutability_revision_conflict_and_replay` |
| Prompt-injection containment | Verified | Catalog/provider content treated as data; fixed action allowlist | `test_prompt_injection_is_untrusted_catalog_data` |
| Commerce and AI analytics | Verified | Aggregate counts without public customer export | `test_admin_ai_telegram_and_export_response_contracts`; merchant Analytics UI |
| Optional external embedding/chat HTTPS adapter | **Mock-verified; live-untested** | Exact host allowlist, public IP, no redirects, bounded UTF-8 JSON, finite numeric vectors, timeout, offline fallback | `test_external_provider_allowlist_and_offline_fallback`; `test_provider_payload_bounds_timeout_pii_and_redirect_contract`; `test_provider_embeddings_reject_invalid_members`; `test_provider_request_rejects_malformed_json_utf8_and_non_finite_numbers` |
| External PII/credential forwarding | Prevented and mock-verified | Catalog-only payload; email blocking; no intentional profiles/secrets | `test_provider_payload_bounds_timeout_pii_and_redirect_contract` |

## 5. Telegram bot and notifications

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Signed bot webhook secret and update replay | Verified locally | `app/telegram.py` | `test_telegram_webhook_secret_replay_commands_and_consent` |
| `/start`, `/orders`, `/help` commands | Verified locally | Synthetic private-chat updates and durable outbox | `test_telegram_webhook_secret_replay_commands_and_consent` |
| Separate notification consent | Verified | User preference checked before shipment outbox creation | `test_telegram_webhook_secret_replay_commands_and_consent` |
| Outbox inspection and retention | Verified | Allowlisted admin DTO; sent/failed 30-day cleanup | `test_admin_ai_telegram_and_export_response_contracts`; `app/main.py` |
| Live Telegram sender | **Mock-verified; live-untested** | Fixed HTTPS host, 4096-character bound, five-second timeout, opt-in guard | `test_telegram_live_adapter_is_fixed_host_bounded_and_demo_guarded` |
| Multi-worker live delivery | **Not included** | Exactly one flusher required; no claim protocol | [INTEGRATIONS](INTEGRATIONS.md) and [OPERATIONS](OPERATIONS.md) |

## 6. Security and operations

| Capability | Status | Implementation | Evidence |
|---|---|---|---|
| Strict bounded input and error contracts | Verified | Pydantic models, unknown-field rejection for first-party JSON, bounded query/body/CSV | `test_registration_validation_csrf_and_account_isolation`; `test_body_rate_security_headers_and_safe_errors`; response-contract error assertions |
| Authentication/authorization on sensitive routes | Verified | Revocable DB sessions and per-route role checks | `test_roles_revoke_and_sensitive_routes`; `test_registration_validation_csrf_and_account_isolation` |
| SQL parameter binding and injection resistance | Verified | Parameterized values and server-selected SQL fragments | `test_sql_injection_is_data_and_tenant_isolation` |
| CSRF, CORS, cookie, and security-header policy | Verified | Same-origin API, no permissive CORS, Strict cookies, CSRF, CSP/frame policy | `test_registration_validation_csrf_and_account_isolation`; `test_body_rate_security_headers_and_safe_errors`; `test_cookie_password_and_production_demo_guards` |
| Rate and body limits | Verified | 30/min auth, 600/min general API, 65,536-byte body cap | `test_body_rate_security_headers_and_safe_errors` |
| Safe media and SSRF boundaries | Verified | Original local SVGs and image allowlist; no arbitrary upload/media proxy | `test_catalog_crud_revisions_and_inactive_variant_visibility`; provider allowlist tests |
| Sanitized logs, exports, and errors | Verified | No request-body/secret logging; allowlisted export/audit/error DTOs | `test_export_excludes_customer_data_and_neutralizes_formulas`; `test_body_rate_security_headers_and_safe_errors`; response-contract tests |
| Demo/production provenance | Verified | Persistent `app_metadata.database_mode`, demo-account guard, fail-closed legacy startup | `test_demo_to_production_restart_refuses_startup`; `test_non_demo_startup_rejects_demo_accounts`; `test_legacy_database_without_provenance_fails_closed` |
| One-time production owner CLI | Verified | Production-only interactive `init-owner`, empty-users check repeated in write transaction, login-aligned email/password boundaries, no default secret or HTTP bootstrap | `test_owner_cli_initializes_once_on_empty_production_db`; `test_owner_cli_rejects_non_production_and_demo_identities`; `test_owner_cli_rejects_mismatched_boundaries_then_allows_normal_init` |
| Versioned migration and restart persistence | Verified | `migrations/001` through `004`; idempotent startup | `test_real_migration_restart_backup_and_restore` |
| Online backup and atomic validated restore | Verified | `app/core.py`, `app/ops.py`, `holo` | `test_real_migration_restart_backup_and_restore`; `test_backup_failure_does_not_replace_live_database` |
| One-command clean launch | Verified | `holo`, exact `requirements.lock` | Clean-copy result in [VERIFICATION](VERIFICATION.md); CI launch smoke |
| Exact dependency locks and audits | Verified | `requirements.lock`, `requirements-dev.lock`, `scripts/check_lock.py` | `./holo test` and both `pip-audit` commands in [VERIFICATION](VERIFICATION.md) |
| Static type checking | Verified | `pyproject.toml` mypy configuration; locked mypy 2.5.0 | `./holo test` runs `mypy app tests scripts`: 28 source files, no issues |
| Static asset build smoke | Verified; no build step required | Native HTML/CSS/JS served directly without bundling/transpilation | Three `node --check` commands and real Chromium journeys in `./holo test` |
| Standalone CI | Written; CI result reported separately | `.github/workflows/ci.yml` | [VERIFICATION](VERIFICATION.md) distinguishes local from CI execution |
| Optional Docker/Compose | Written; environment-dependent | `Dockerfile`, `compose.yaml`, `holo container` | CI container job; local execution limitation in [VERIFICATION](VERIFICATION.md) |

## 7. Historical feature disposition

The candidate is a clean-room unification, not a copy of any historical tree. Exact source hashes, blob comparisons, defect evidence, and rights notes are not included in this candidate.

| Historical capability | Disposition in this candidate |
|---|---|
| FastAPI service/repository/unit-of-work variants | Replaced by one FastAPI service and explicit parameterized SQLite transactions; duplicate layers removed |
| Buyer/staff authentication and security helpers | Replaced with revocable sessions, PBKDF2, CSRF, roles, and signed Telegram authentication; fallback secrets/bypasses removed |
| Catalog/categories/tags/products/options/SKU | Reimplemented with working buyer and merchant API/UI and shared DTOs |
| Media proxy and uploads | Replaced by original local SVG assets and an allowlist; arbitrary upload/remote proxy excluded to remove SSRF/upload surface |
| Cart/address/shipping/checkout/orders | Reimplemented with user isolation, server totals, quote hashes, atomic reservation, idempotency, and recovery |
| Nuxt buyer, Nuxt admin, and Streamlit admin | Replaced by two same-origin static SPAs and one design system; duplicate admin stacks removed |
| Telegram Mini App, bot handlers, invoice payments | Mini App/bot contracts reimplemented; invoice charging replaced by manual and synthetic-only payment flows |
| Dashboard and response helpers | Replaced by consistent aggregate queries and one error/DTO contract; broken/stub historical helpers not reused |
| tRPC/schema/UI/workspace packages | Replaced by versioned REST, Pydantic input contracts, allowlisted output DTOs, and shared static JS/CSS |
| Random/mock embeddings and recommendations | Replaced by deterministic local vectors, real similarity, and consented expiring signals |
| Hardcoded/simulated AI agent plans | Replaced by data-derived immutable plans with human approval and revision/replay checks |
| AI worker/Redis/scheduler | Excluded as redundant for single-node scope; bounded synchronous work and durable DB records used |
| Reviews and subscriptions/composables | Excluded because no complete trustworthy historical contract exists and they are not required for this release |
| Audit and analytics | Reimplemented with append-only sanitized records and aggregate merchant metrics |
| Landing page and provider-specific deployment scripts | Excluded as unrelated or non-portable; README, storefront, Dockerfile, and Compose are the entry points |
| Migrations, import/export, backup/restore | Added as complete candidate functionality with real operation tests |

## Explicit release boundaries

This matrix is evidence for a release **candidate**, not independent certification. Live external AI, live Telegram delivery, real payment processing, multi-replica rate limiting, PostgreSQL/pgvector, multi-tenancy, and production deployment remain unimplemented or untested as labeled. Independent audit and explicit owner approval are required before publication.
