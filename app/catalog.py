from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from .ai import semantic_rank, similar_products
from .core import APIError, money
from .deps import ConfigDep, DatabaseDep

router = APIRouter(prefix="/api")
IMAGE_ALLOWLIST = {
    "headphones.svg",
    "shirt.svg",
    "mug.svg",
    "band.svg",
    "lamp.svg",
    "stand.svg",
    "category.svg",
    "product.svg",
}


def variant_dict(row: Any) -> dict[str, Any]:
    attributes = json.loads(row["attributes"])
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "sku": row["sku"],
        "attributes": attributes,
        "name": " / ".join(str(value) for value in attributes.values()),
        "price": money(row["price_cents"]),
        "stock": row["stock"],
        "low_stock_threshold": row["low_stock_threshold"],
        "active": bool(row["active"]),
        "revision": row["revision"],
    }


def product_dict(
    row: Any, variants: list[Any], score: float | None = None, include_inactive: bool = False
) -> dict[str, Any]:
    image = row["image"] if row["image"] in IMAGE_ALLOWLIST else "product.svg"
    visible_variants = [
        variant_dict(variant) for variant in variants if include_inactive or variant["active"]
    ]
    result = {
        "id": row["id"],
        "category": {
            "id": row["category_id"],
            "name": row["category_name"],
            "slug": row["category_slug"],
        },
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"],
        "details": row["details"],
        "tags": json.loads(row["tags"]),
        "image_url": "/assets/" + image,
        "active": bool(row["active"]),
        "revision": row["revision"],
        "variants": visible_variants,
        "min_price_cents": min(
            (variant["price_cents"] for variant in variants if variant["active"]), default=None
        ),
        "total_stock": sum(variant["stock"] for variant in variants if variant["active"]),
    }
    if score is not None:
        result["semantic_score"] = score
    return result


def serialize_many(
    conn: Any,
    rows: list[Any],
    scores: dict[int, float] | None = None,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    if not rows:
        return []
    ids = [row["id"] for row in rows]
    placeholders = ",".join("?" for _ in ids)
    variants = conn.execute(
        f"SELECT * FROM variants WHERE product_id IN ({placeholders}) ORDER BY id", ids
    ).fetchall()
    grouped: dict[int, list[Any]] = {product_id: [] for product_id in ids}
    for variant in variants:
        grouped[variant["product_id"]].append(variant)
    return [
        product_dict(
            row, grouped[row["id"]], scores.get(row["id"]) if scores else None, include_inactive
        )
        for row in rows
    ]


PRODUCT_SELECT = "SELECT p.*, c.name AS category_name, c.slug AS category_slug FROM products p JOIN categories c ON c.id=p.category_id"


@router.get("/categories")
def categories(db: DatabaseDep) -> dict:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, name, slug, description FROM categories WHERE active=1 ORDER BY name"
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.get("/products")
def products(
    db: DatabaseDep,
    config: ConfigDep,
    q: str = Query(default="", max_length=100),
    category: str = Query(default="", max_length=80),
    min_price: int = Query(default=0, ge=0, le=100000000),
    max_price: int = Query(default=100000000, ge=0, le=100000000),
    sort: str = Query(default="featured", pattern="^(featured|price_asc|price_desc|name)$"),
    semantic: bool = False,
    page: int = Query(default=1, ge=1, le=10000),
    page_size: int = Query(default=12, ge=1, le=24),
) -> dict:
    if min_price > max_price:
        raise APIError(422, "invalid_price_range", "Minimum price cannot exceed maximum price")
    provider = "sqlite-keyword-v1"
    with db.read() as conn:
        if semantic and q.strip():
            ranked, provider = semantic_rank(conn, q.strip(), config, 100)
            candidates = [
                item
                for item in ranked
                if not category or item["product"]["category_slug"] == category
            ]
            prices = {}
            if candidates:
                ids = [item["product"]["id"] for item in candidates]
                placeholders = ",".join("?" for _ in ids)
                price_rows = conn.execute(
                    f"SELECT product_id, MIN(price_cents) AS minimum, MAX(price_cents) AS maximum FROM variants WHERE product_id IN ({placeholders}) AND active=1 GROUP BY product_id",
                    ids,
                ).fetchall()
                prices = {row["product_id"]: row for row in price_rows}
            rows = []
            scores = {}
            for item in candidates:
                row = item["product"]
                price = prices.get(row["id"])
                if not price or price["maximum"] < min_price or price["minimum"] > max_price:
                    continue
                rows.append(row)
                scores[row["id"]] = item["score"]
            total = len(rows)
            selected = rows[(page - 1) * page_size : page * page_size]
            items = serialize_many(conn, selected, scores)
        else:
            clauses = ["p.active=1", "c.active=1"]
            params: list[Any] = []
            if category:
                clauses.append("c.slug=?")
                params.append(category)
            if q.strip():
                escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                clauses.append(
                    "(p.name LIKE ? ESCAPE '\\' OR p.description LIKE ? ESCAPE '\\' OR p.details LIKE ? ESCAPE '\\' OR p.tags LIKE ? ESCAPE '\\')"
                )
                term = f"%{escaped}%"
                params.extend([term, term, term, term])
            clauses.append(
                "EXISTS (SELECT 1 FROM variants v WHERE v.product_id=p.id AND v.active=1 AND v.price_cents BETWEEN ? AND ?)"
            )
            params.extend([min_price, max_price])
            where = " AND ".join(clauses)
            total = conn.execute(
                f"SELECT COUNT(*) FROM products p JOIN categories c ON c.id=p.category_id WHERE {where}",
                params,
            ).fetchone()[0]
            order = {
                "featured": "p.id",
                "price_asc": "(SELECT MIN(price_cents) FROM variants v WHERE v.product_id=p.id AND v.active=1) ASC, p.id",
                "price_desc": "(SELECT MIN(price_cents) FROM variants v WHERE v.product_id=p.id AND v.active=1) DESC, p.id",
                "name": "p.name COLLATE NOCASE, p.id",
            }[sort]
            rows = conn.execute(
                f"{PRODUCT_SELECT} WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                params + [page_size, (page - 1) * page_size],
            ).fetchall()
            items = serialize_many(conn, rows)
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "provider": provider,
        "query": q,
    }


@router.get("/products/{product_id}")
def product(product_id: int, db: DatabaseDep, config: ConfigDep) -> dict:
    with db.read() as conn:
        row = conn.execute(
            PRODUCT_SELECT + " WHERE p.id=? AND p.active=1 AND c.active=1", (product_id,)
        ).fetchone()
        if not row:
            raise APIError(404, "product_not_found", "Product not found")
        item = serialize_many(conn, [row])[0]
        related = similar_products(conn, product_id)
        related_rows = [entry["product"] for entry in related]
        scores = {entry["product"]["id"]: entry["score"] for entry in related}
        recommendations = serialize_many(conn, related_rows, scores)
    return {
        "product": item,
        "recommendations": recommendations,
        "provider": "offline-deterministic-v1",
    }


@router.get("/shipping-methods")
def shipping_methods(db: DatabaseDep) -> dict:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM shipping_methods WHERE active=1 ORDER BY price_cents, id"
        ).fetchall()
    return {
        "items": [
            {
                "id": row["id"],
                "name": row["name"],
                "countries": json.loads(row["countries"]),
                "price": money(row["price_cents"]),
                "tax_rate_bps": row["tax_rate_bps"],
                "estimated_days": row["estimated_days"],
            }
            for row in rows
        ]
    }
