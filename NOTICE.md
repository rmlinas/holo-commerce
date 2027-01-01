# Notices

## Clean-room implementation

HOLO Commerce is a new clean-room implementation informed by feature contracts and defect analysis of earlier HOLO prototypes. No historical source file, environment file, credential, customer record, database dump, generated dependency, cookie, or prototype image is included in this candidate.

The MIT license in this repository applies to the new application code, schema, tests, synthetic catalog content, documentation, and original SVG artwork created for this candidate. HOLO and earlier prototype names are used for attribution only; no trademark ownership or rights transfer is asserted.

## Synthetic content

All demo identities use the reserved `.test` domain. Products, prices, stock, addresses, orders, Telegram identities, payment events, and analytics in the demo are synthetic. No real customer or production endpoint is required or contacted by the test suite.

## Third-party software

FastAPI, Pydantic, Uvicorn, Starlette, Playwright, pytest, Ruff, pip-audit, Python, Node.js, Docker, and other dependencies retain their respective licenses. Dependency packages are not vendored in this repository. See `docs/THIRD-PARTY.md` for the exact locked-package license inventory. The optional container build uses the Python base image under its own license.

## External services

Telegram, external AI providers, and payment providers are not endorsed by this project. Their names and API contracts belong to their respective owners. Live provider behavior is not claimed as tested; see `docs/INTEGRATIONS.md` and `docs/VERIFICATION.md`.
