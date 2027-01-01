from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core import Config, canonical, timestamp
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent


def percentile(values: Sequence[float], ratio: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * ratio) - 1)]


def tree_sha256() -> str:
    digest = hashlib.sha256()
    for directory in ("app", "migrations", "static", "tests"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(str(path.relative_to(ROOT)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def measure(client: TestClient, path: str, requests: int, counter: dict[str, int]) -> dict:
    for _ in range(3):
        response = client.get(path)
        assert response.status_code == 200
    timings = []
    queries = []
    for _ in range(requests):
        counter["queries"] = 0
        started = time.perf_counter()
        response = client.get(path)
        elapsed = (time.perf_counter() - started) * 1000
        assert response.status_code == 200
        timings.append(elapsed)
        queries.append(counter["queries"])
    return {
        "requests": requests,
        "p50_ms": round(percentile(timings, 0.50), 3),
        "p95_ms": round(percentile(timings, 0.95), 3),
        "mean_ms": round(sum(timings) / len(timings), 3),
        "sql_queries_min": min(queries),
        "sql_queries_median": percentile(queries, 0.50),
        "sql_queries_max": max(queries),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--products", type=int, default=250)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "performance.json")
    arguments = parser.parse_args()
    if arguments.requests < 1 or not 6 <= arguments.products <= 10000:
        parser.error("requests must be positive and products must be between 6 and 10000")
    with tempfile.TemporaryDirectory() as temporary:
        config = Config(
            env="test",
            data_dir=Path(temporary),
            demo_mode=True,
            secret_key="benchmark-secret-with-at-least-32-characters",
        )
        app = create_app(config)
        with TestClient(app) as client:
            database = app.state.db
            with database.write() as conn:
                for index in range(6, arguments.products):
                    topic = (
                        "audio music headphones",
                        "workspace desk laptop",
                        "cotton shirt clothing",
                    )[index % 3]
                    name = f"Synthetic Product {index + 1:04d}"
                    cursor = conn.execute(
                        "INSERT INTO products(category_id, name, slug, description, details, tags, image, created_at, updated_at) VALUES (1, ?, ?, ?, '', ?, 'product.svg', ?, ?)",
                        (
                            name,
                            f"synthetic-product-{index + 1:04d}",
                            f"Deterministic synthetic catalog item about {topic} for benchmark coverage.",
                            canonical([topic.split()[0], "benchmark"]),
                            timestamp(),
                            timestamp(),
                        ),
                    )
                    conn.execute(
                        "INSERT INTO variants(product_id, sku, attributes, price_cents, stock, created_at, updated_at) VALUES (?, ?, '{}', ?, 20, ?, ?)",
                        (
                            cursor.lastrowid,
                            f"BENCH-{index + 1:04d}",
                            1000 + index * 10,
                            timestamp(),
                            timestamp(),
                        ),
                    )
            original_connect = database.connect
            counter = {"queries": 0}

            def counted_connect():
                connection = original_connect()
                connection.set_trace_callback(
                    lambda statement: counter.__setitem__("queries", counter["queries"] + 1)
                )
                return connection

            database.connect = counted_connect
            keyword = measure(
                client, "/api/products?page_size=24&sort=price_asc", arguments.requests, counter
            )
            semantic = measure(
                client,
                "/api/products?semantic=true&q=workspace&page_size=24",
                arguments.requests,
                counter,
            )
    files: list[dict[str, Any]] = []
    for path in (ROOT / "static").rglob("*"):
        if path.is_file() and path.suffix in {".html", ".css", ".js", ".svg"}:
            files.append({"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size})
    result = {
        "generated_at": timestamp(),
        "source_tree_sha256": tree_sha256(),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "method": "FastAPI TestClient in one process; temporary SQLite/WAL database; three warmups per route; connection PRAGMAs excluded from SQL counts; nearest-rank percentiles",
        "product_count": arguments.products,
        "routes": {"keyword_filter_sort": keyword, "semantic_search": semantic},
        "bundle": {
            "total_bytes": sum(item["bytes"] for item in files),
            "files": sorted(files, key=lambda item: item["bytes"], reverse=True),
        },
        "limitations": "Single sandbox process and local synthetic data only. This is not a production capacity, multi-writer, network latency, external AI provider, or pgvector benchmark.",
    }
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    markdown = f"""# Performance evidence

Generated: {result["generated_at"]}

Source tree SHA-256: `{result["source_tree_sha256"]}`

## Method

{result["method"]}. The catalog contains **{arguments.products} synthetic products**. Each route was called {arguments.requests} times after three warmups. Timings include FastAPI routing, SQL, serialization and local vector ranking, but no external network.

Environment: Python {result["environment"]["python"]}, {result["environment"]["platform"]}.

## Results

| Route | Requests | p50 ms | p95 ms | Mean ms | SQL min | SQL median | SQL max |
|---|---:|---:|---:|---:|---:|---:|---:|
| Keyword filter/sort | {keyword["requests"]} | {keyword["p50_ms"]} | {keyword["p95_ms"]} | {keyword["mean_ms"]} | {keyword["sql_queries_min"]} | {keyword["sql_queries_median"]} | {keyword["sql_queries_max"]} |
| Semantic search | {semantic["requests"]} | {semantic["p50_ms"]} | {semantic["p95_ms"]} | {semantic["mean_ms"]} | {semantic["sql_queries_min"]} | {semantic["sql_queries_median"]} | {semantic["sql_queries_max"]} |

The static HTML/CSS/JS/SVG bundle is **{result["bundle"]["total_bytes"]:,} bytes** before HTTP compression. Screenshots and development dependencies are excluded.

## Limits

{result["limitations"]}

Reproduce with `./holo benchmark --requests 100 --products 250`. Machine-readable evidence is in `docs/performance.json`.
"""
    (ROOT / "docs" / "PERFORMANCE.md").write_text(markdown)
    print(
        json.dumps(
            {
                "output": str(arguments.output),
                "keyword": keyword,
                "semantic": semantic,
                "bundle_bytes": result["bundle"]["total_bytes"],
            }
        )
    )


if __name__ == "__main__":
    main()
