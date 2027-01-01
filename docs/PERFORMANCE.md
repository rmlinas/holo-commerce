# Performance evidence

Generated: 2026-12-31T14:06:39.609991Z

Source tree SHA-256: `f63cf1f2cebaeca37b7e86836f70211eff14175d41695af9cfc51cdcee74d082`

## Method

FastAPI TestClient in one process; temporary SQLite/WAL database; three warmups per route; connection PRAGMAs excluded from SQL counts; nearest-rank percentiles. The catalog contains **250 synthetic products**. Each route was called 100 times after three warmups. Timings include FastAPI routing, SQL, serialization and local vector ranking, but no external network.

Environment: Python 3.12.16, Linux-6.18.62-x86_64-with-glibc2.41.

## Results

| Route | Requests | p50 ms | p95 ms | Mean ms | SQL min | SQL median | SQL max |
|---|---:|---:|---:|---:|---:|---:|---:|
| Keyword filter/sort | 100 | 8.091 | 9.017 | 8.205 | 3 | 3 | 3 |
| Semantic search | 100 | 27.569 | 31.362 | 28.291 | 3 | 3 | 3 |

The static HTML/CSS/JS/SVG bundle is **97,409 bytes** before HTTP compression. Screenshots and development dependencies are excluded.

## Limits

Single sandbox process and local synthetic data only. This is not a production capacity, multi-writer, network latency, external AI provider, or pgvector benchmark.

Reproduce with `./holo benchmark --requests 100 --products 250`. Machine-readable evidence is in `docs/performance.json`.
