from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from pydantic import Field

from .core import APIError, Contract, authenticate, money, require_csrf, timestamp
from .deps import DatabaseDep

router = APIRouter(prefix="/api/cart")


class CartItemInput(Contract):
    quantity: int = Field(ge=0, le=99)


def ensure_cart(conn: Any, user_id: int) -> int:
    row = conn.execute("SELECT id FROM carts WHERE user_id=?", (user_id,)).fetchone()
    if row:
        return row["id"]
    cursor = conn.execute(
        "INSERT INTO carts(user_id, updated_at) VALUES (?, ?)", (user_id, timestamp())
    )
    return cursor.lastrowid


def cart_payload(conn: Any, user_id: int) -> dict:
    cart = conn.execute("SELECT id FROM carts WHERE user_id=?", (user_id,)).fetchone()
    if not cart:
        return {"items": [], "subtotal": money(0), "total_quantity": 0, "distinct_items": 0}
    rows = conn.execute(
        "SELECT ci.quantity, v.*, p.name AS product_name, p.slug AS product_slug, p.image, p.active AS product_active FROM cart_items ci JOIN variants v ON v.id=ci.variant_id JOIN products p ON p.id=v.product_id WHERE ci.cart_id=? ORDER BY ci.variant_id",
        (cart["id"],),
    ).fetchall()
    items = []
    subtotal = 0
    for row in rows:
        available = bool(row["active"] and row["product_active"])
        line_total = row["price_cents"] * row["quantity"]
        if available:
            subtotal += line_total
        items.append(
            {
                "variant_id": row["id"],
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "product_slug": row["product_slug"],
                "variant_name": json.loads(row["attributes"]),
                "sku": row["sku"],
                "quantity": row["quantity"],
                "stock": row["stock"],
                "available": available,
                "unit_price": money(row["price_cents"]),
                "line_total": money(line_total),
            }
        )
    return {
        "items": items,
        "subtotal": money(subtotal),
        "total_quantity": sum(item["quantity"] for item in items),
        "distinct_items": len(items),
    }


@router.get("")
def get_cart(request: Request, db: DatabaseDep) -> dict:
    auth = authenticate(request, db)
    with db.read() as conn:
        return cart_payload(conn, auth["id"])


@router.put("/items/{variant_id}")
def set_item(request: Request, db: DatabaseDep, variant_id: int, payload: CartItemInput) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    with db.write() as conn:
        cart_id = ensure_cart(conn, auth["id"])
        if payload.quantity:
            variant = conn.execute(
                "SELECT v.id, v.stock, v.active, p.active AS product_active FROM variants v JOIN products p ON p.id=v.product_id WHERE v.id=?",
                (variant_id,),
            ).fetchone()
            if not variant or not variant["active"] or not variant["product_active"]:
                raise APIError(404, "variant_not_found", "Product variant is not available")
            if payload.quantity > variant["stock"]:
                raise APIError(
                    409, "insufficient_stock", f"Only {variant['stock']} units are available"
                )
            count = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) FROM cart_items WHERE cart_id=?", (cart_id,)
            ).fetchone()[0]
            existing = conn.execute(
                "SELECT quantity FROM cart_items WHERE cart_id=? AND variant_id=?",
                (cart_id, variant_id),
            ).fetchone()
            previous = existing["quantity"] if existing else 0
            if count - previous + payload.quantity > 50:
                raise APIError(422, "cart_limit", "A cart can contain at most 50 units")
            conn.execute(
                "INSERT INTO cart_items(cart_id, variant_id, quantity) VALUES (?, ?, ?) ON CONFLICT(cart_id, variant_id) DO UPDATE SET quantity=excluded.quantity",
                (cart_id, variant_id, payload.quantity),
            )
        else:
            conn.execute(
                "DELETE FROM cart_items WHERE cart_id=? AND variant_id=?", (cart_id, variant_id)
            )
        conn.execute("UPDATE carts SET updated_at=? WHERE id=?", (timestamp(), cart_id))
        result = cart_payload(conn, auth["id"])
    return result


@router.delete("")
def clear_cart(request: Request, db: DatabaseDep) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    with db.write() as conn:
        cart = conn.execute("SELECT id FROM carts WHERE user_id=?", (auth["id"],)).fetchone()
        if cart:
            conn.execute("DELETE FROM cart_items WHERE cart_id=?", (cart["id"],))
            conn.execute("UPDATE carts SET updated_at=? WHERE id=?", (timestamp(), cart["id"]))
    return {"items": [], "subtotal": money(0), "total_quantity": 0, "distinct_items": 0}
