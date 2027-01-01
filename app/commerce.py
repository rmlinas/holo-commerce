from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import Field, ValidationError

from .core import (
    APIError,
    Config,
    Contract,
    audit,
    authenticate,
    canonical,
    digest,
    money,
    parse_time,
    require_csrf,
    timestamp,
    utcnow,
)
from .deps import ConfigDep, DatabaseDep

router = APIRouter(prefix="/api")


class AddressInput(Contract):
    name: str = Field(min_length=1, max_length=80)
    line1: str = Field(min_length=1, max_length=120)
    line2: str = Field(default="", max_length=120)
    city: str = Field(min_length=1, max_length=80)
    postal_code: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9 -]+$")
    country: str = Field(pattern="^[A-Z]{2}$")


class QuoteInput(Contract):
    address: AddressInput
    shipping_method_id: int = Field(gt=0)
    payment_method: Literal["manual", "test"]


class OrderInput(Contract):
    quote_id: str = Field(min_length=36, max_length=36)
    quote_hash: str = Field(min_length=64, max_length=64, pattern="^[a-f0-9]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class SimulationInput(Contract):
    order_id: int = Field(gt=0)
    outcome: Literal["paid", "cancelled"] = "paid"


class WebhookInput(Contract):
    event_id: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    order_id: int = Field(gt=0)
    amount_cents: int = Field(ge=0)
    currency: Literal["EUR"]
    status: Literal["paid", "cancelled"]
    provider: Literal["holo-synthetic-test"]
    created_at: str = Field(min_length=20, max_length=40)


def restock_order(conn: Any, order: Any, now: str) -> None:
    if order["restocked_at"]:
        return
    items = conn.execute(
        "SELECT variant_id, quantity FROM order_items WHERE order_id=?", (order["id"],)
    ).fetchall()
    for item in items:
        conn.execute(
            "UPDATE variants SET stock=stock+?, revision=revision+1, updated_at=? WHERE id=?",
            (item["quantity"], now, item["variant_id"]),
        )
    conn.execute(
        "UPDATE orders SET restocked_at=? WHERE id=? AND restocked_at IS NULL", (now, order["id"])
    )


def expire_order(conn: Any, order: Any, now: datetime) -> bool:
    if order["status"] != "pending" or parse_time(order["expires_at"]) > now:
        return False
    now_text = timestamp(now)
    changed = conn.execute(
        "UPDATE orders SET status='expired', revision=revision+1, updated_at=? WHERE id=? AND status='pending' AND expires_at<=?",
        (now_text, order["id"], now_text),
    ).rowcount
    if changed != 1:
        return False
    restock_order(conn, order, now_text)
    audit(conn, None, "order_expired", "order", order["id"], {"status": "expired"})
    return True


def recover_expired(conn: Any, now: datetime | None = None) -> int:
    current = now or utcnow()
    rows = conn.execute(
        "SELECT * FROM orders WHERE status='pending' AND expires_at<=?",
        (timestamp(current),),
    ).fetchall()
    return sum(1 for order in rows if expire_order(conn, order, current))


def build_quote(conn: Any, user_id: int, payload: QuoteInput, config: Config) -> dict[str, Any]:
    if payload.payment_method == "test" and config.env == "production":
        raise APIError(
            403, "test_payments_disabled", "Synthetic test payments are forbidden in production"
        )
    cart = conn.execute("SELECT id FROM carts WHERE user_id=?", (user_id,)).fetchone()
    if not cart:
        raise APIError(422, "cart_empty", "Add at least one product before checkout")
    rows = conn.execute(
        "SELECT ci.quantity, v.id AS variant_id, v.sku, v.price_cents, v.stock, v.active AS variant_active, v.attributes, p.id AS product_id, p.name AS product_name, p.active AS product_active, p.revision AS product_revision FROM cart_items ci JOIN variants v ON v.id=ci.variant_id JOIN products p ON p.id=v.product_id WHERE ci.cart_id=? ORDER BY v.id",
        (cart["id"],),
    ).fetchall()
    if not rows:
        raise APIError(422, "cart_empty", "Add at least one product before checkout")
    if sum(row["quantity"] for row in rows) > 50 or len(rows) > 50:
        raise APIError(422, "cart_limit", "Checkout is limited to 50 units")
    items = []
    subtotal = 0
    for row in rows:
        if not row["variant_active"] or not row["product_active"]:
            raise APIError(409, "cart_changed", f"{row['product_name']} is no longer available")
        if row["quantity"] > row["stock"]:
            raise APIError(
                409,
                "insufficient_stock",
                f"Only {row['stock']} units of {row['sku']} are available",
            )
        line_total = row["price_cents"] * row["quantity"]
        subtotal += line_total
        items.append(
            {
                "variant_id": row["variant_id"],
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "variant_name": json.loads(row["attributes"]),
                "sku": row["sku"],
                "quantity": row["quantity"],
                "unit_price_cents": row["price_cents"],
                "line_total_cents": line_total,
                "product_revision": row["product_revision"],
            }
        )
    shipping = conn.execute(
        "SELECT * FROM shipping_methods WHERE id=? AND active=1", (payload.shipping_method_id,)
    ).fetchone()
    if not shipping or payload.address.country not in json.loads(shipping["countries"]):
        raise APIError(
            422,
            "shipping_unavailable",
            "This shipping method is not available for the selected country",
        )
    tax_cents = ((subtotal + shipping["price_cents"]) * shipping["tax_rate_bps"] + 5000) // 10000
    total = subtotal + shipping["price_cents"] + tax_cents
    return {
        "version": 1,
        "currency": "EUR",
        "items": items,
        "address": payload.address.model_dump(),
        "shipping": {
            "id": shipping["id"],
            "name": shipping["name"],
            "revision": shipping["revision"],
            "price_cents": shipping["price_cents"],
            "tax_rate_bps": shipping["tax_rate_bps"],
            "estimated_days": shipping["estimated_days"],
        },
        "payment_method": payload.payment_method,
        "subtotal_cents": subtotal,
        "shipping_cents": shipping["price_cents"],
        "tax_cents": tax_cents,
        "total_cents": total,
        "input": payload.model_dump(),
    }


def quote_response(
    quote: dict[str, Any], quote_id: str, quote_hash: str, expires_at: str, reservation_minutes: int
) -> dict[str, Any]:
    result = {key: value for key, value in quote.items() if key != "input"}
    result.update(
        {
            "id": quote_id,
            "quote_hash": quote_hash,
            "expires_at": expires_at,
            "subtotal": money(quote["subtotal_cents"]),
            "shipping_cost": money(quote["shipping_cents"]),
            "tax": money(quote["tax_cents"]),
            "total": money(quote["total_cents"]),
            "limits": {
                "countries": ["LT", "LV", "EE"],
                "tax_rate_bps_max": 3000,
                "reservation_minutes": reservation_minutes,
                "live_tax_compliance": False,
            },
        }
    )
    return result


@router.post("/checkout/quote", status_code=201)
def create_quote(request: Request, db: DatabaseDep, config: ConfigDep, payload: QuoteInput) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    with db.write() as conn:
        recover_expired(conn)
    with db.write() as conn:
        quote = build_quote(conn, auth["id"], payload, config)
        quote_id = str(uuid.uuid4())
        quote_hash = digest(quote)
        expires = timestamp(utcnow() + timedelta(minutes=config.quote_minutes))
        conn.execute(
            "INSERT INTO quotes(id, user_id, payload, payload_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            (quote_id, auth["id"], canonical(quote), quote_hash, timestamp(), expires),
        )
        result = quote_response(quote, quote_id, quote_hash, expires, config.reservation_minutes)
    return result


def order_dict(conn: Any, order: Any, include_address: bool = True) -> dict[str, Any]:
    items = conn.execute(
        "SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order["id"],)
    ).fetchall()
    result = {
        "id": order["id"],
        "order_number": order["order_number"],
        "status": order["status"],
        "currency": order["currency"],
        "subtotal": money(order["subtotal_cents"]),
        "shipping_cost": money(order["shipping_cents"]),
        "tax": money(order["tax_cents"]),
        "total": money(order["total_cents"]),
        "payment_method": order["payment_method"],
        "shipping_method_id": order["shipping_method_id"],
        "items": [
            {
                "product_name": row["product_name"],
                "variant_name": json.loads(row["variant_name"])
                if row["variant_name"].startswith("{")
                else row["variant_name"],
                "sku": row["sku"],
                "quantity": row["quantity"],
                "unit_price": money(row["unit_price_cents"]),
                "line_total": money(row["line_total_cents"]),
            }
            for row in items
        ],
        "created_at": order["created_at"],
        "updated_at": order["updated_at"],
        "expires_at": order["expires_at"],
        "paid_at": order["paid_at"],
        "revision": order["revision"],
    }
    if include_address:
        result["address"] = json.loads(order["address_json"])
    return result


@router.post("/checkout/orders", status_code=201)
def create_order(request: Request, db: DatabaseDep, config: ConfigDep, payload: OrderInput) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    with db.write() as conn:
        recover_expired(conn)
    with db.write() as conn:
        existing = conn.execute(
            "SELECT * FROM orders WHERE user_id=? AND idempotency_key=?",
            (auth["id"], payload.idempotency_key),
        ).fetchone()
        if existing:
            if existing["quote_id"] != payload.quote_id or not hmac.compare_digest(
                existing["quote_hash"], payload.quote_hash
            ):
                raise APIError(
                    409,
                    "idempotency_conflict",
                    "This idempotency key was already used for a different checkout",
                )
            result = order_dict(conn, existing)
            result["idempotent_replay"] = True
            return result
        quote_row = conn.execute(
            "SELECT * FROM quotes WHERE id=? AND user_id=?", (payload.quote_id, auth["id"])
        ).fetchone()
        if not quote_row or not hmac.compare_digest(quote_row["payload_hash"], payload.quote_hash):
            raise APIError(409, "quote_conflict", "Quote is invalid; request a new quote")
        if parse_time(quote_row["expires_at"]) <= utcnow():
            raise APIError(409, "quote_expired", "Quote has expired; request a new quote")
        if conn.execute("SELECT 1 FROM orders WHERE quote_id=?", (payload.quote_id,)).fetchone():
            raise APIError(409, "quote_reused", "Quote was already used; request a new quote")
        stored = json.loads(quote_row["payload"])
        current = build_quote(conn, auth["id"], QuoteInput.model_validate(stored["input"]), config)
        if not hmac.compare_digest(digest(current), quote_row["payload_hash"]):
            raise APIError(
                409, "quote_conflict", "Cart, price or shipping changed; review a new quote"
            )
        now = utcnow()
        now_text = timestamp(now)
        order_number = "HOLO-" + now.strftime("%Y") + "-" + uuid.uuid4().hex[:8].upper()
        cursor = conn.execute(
            "INSERT INTO orders(order_number, user_id, status, currency, subtotal_cents, shipping_cents, tax_cents, total_cents, shipping_method_id, address_json, payment_method, quote_id, quote_hash, idempotency_key, created_at, updated_at, expires_at) VALUES (?, ?, 'pending', 'EUR', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                order_number,
                auth["id"],
                current["subtotal_cents"],
                current["shipping_cents"],
                current["tax_cents"],
                current["total_cents"],
                current["shipping"]["id"],
                canonical(current["address"]),
                current["payment_method"],
                payload.quote_id,
                payload.quote_hash,
                payload.idempotency_key,
                now_text,
                now_text,
                timestamp(now + timedelta(minutes=config.reservation_minutes)),
            ),
        )
        order_id = cursor.lastrowid
        for item in current["items"]:
            changed = conn.execute(
                "UPDATE variants SET stock=stock-?, revision=revision+1, updated_at=? WHERE id=? AND stock>=? AND active=1",
                (item["quantity"], now_text, item["variant_id"], item["quantity"]),
            ).rowcount
            if changed != 1:
                raise APIError(
                    409,
                    "inventory_conflict",
                    f"Insufficient stock for {item['sku']}; no order was created",
                )
            variant_name = canonical(item["variant_name"])
            conn.execute(
                "INSERT INTO order_items(order_id, variant_id, product_name, variant_name, sku, quantity, unit_price_cents, line_total_cents) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    order_id,
                    item["variant_id"],
                    item["product_name"],
                    variant_name,
                    item["sku"],
                    item["quantity"],
                    item["unit_price_cents"],
                    item["line_total_cents"],
                ),
            )
            if auth["ai_consent"]:
                conn.execute(
                    "INSERT INTO ai_events(user_id, product_id, event_type, created_at) VALUES (?, ?, 'purchase', ?)",
                    (auth["id"], item["product_id"], now_text),
                )
        cart = conn.execute("SELECT id FROM carts WHERE user_id=?", (auth["id"],)).fetchone()
        if cart:
            conn.execute("DELETE FROM cart_items WHERE cart_id=?", (cart["id"],))
        audit(
            conn,
            auth["id"],
            "order_created",
            "order",
            order_id,
            {"status": "pending", "count": len(current["items"])},
        )
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        result = order_dict(conn, order)
        result["idempotent_replay"] = False
    return result


@router.get("/orders")
def order_history(request: Request, db: DatabaseDep, page: int = 1, page_size: int = 10) -> dict:
    auth = authenticate(request, db)
    if page < 1 or not 1 <= page_size <= 50:
        raise APIError(422, "invalid_pagination", "Invalid pagination")
    with db.write() as conn:
        recover_expired(conn)
    with db.write() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE user_id=?", (auth["id"],)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (auth["id"], page_size, (page - 1) * page_size),
        ).fetchall()
        items = [order_dict(conn, row, False) for row in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/orders/{order_id}")
def order_detail(request: Request, db: DatabaseDep, order_id: int) -> dict:
    auth = authenticate(request, db)
    with db.write() as conn:
        recover_expired(conn)
    with db.write() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, auth["id"])
        ).fetchone()
        if not order:
            raise APIError(404, "order_not_found", "Order not found")
        return order_dict(conn, order)


@router.post("/orders/{order_id}/cancel")
def cancel_order(request: Request, db: DatabaseDep, order_id: int) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    expired = False
    result: dict | None = None
    with db.write() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, auth["id"])
        ).fetchone()
        if not order:
            raise APIError(404, "order_not_found", "Order not found")
        current = utcnow()
        if expire_order(conn, order, current):
            expired = True
        elif order["status"] != "pending" or order["restocked_at"]:
            raise APIError(
                409, "invalid_transition", "Only a pending, unrestocked order can be cancelled"
            )
        else:
            now = timestamp(current)
            restock_order(conn, order, now)
            changed = conn.execute(
                "UPDATE orders SET status='cancelled', revision=revision+1, updated_at=? WHERE id=? AND status='pending' AND restocked_at IS NOT NULL AND expires_at>?",
                (now, order_id, now),
            ).rowcount
            if changed != 1:
                raise APIError(409, "invalid_transition", "Order changed concurrently")
            audit(conn, auth["id"], "order_cancelled", "order", order_id, {"status": "cancelled"})
            result = order_dict(
                conn, conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            )
    if expired:
        raise APIError(409, "order_expired", "Order reservation has expired")
    assert result is not None
    return result


@router.post("/admin/orders/recover-expired")
def recover_expired_route(request: Request, db: DatabaseDep) -> dict:
    auth = authenticate(request, db, ("owner", "staff"))
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, ("owner", "staff"), conn=conn)
        count = recover_expired(conn)
        audit(conn, auth["id"], "expired_orders_recovered", "order", "batch", {"count": count})
    return {"recovered": count}


def payment_secret(config: Config) -> bytes:
    if config.env == "production":
        raise APIError(
            503, "payment_test_disabled", "Synthetic payments are forbidden in production"
        )
    if config.payment_test_secret:
        if len(config.payment_test_secret) < 32:
            raise APIError(
                503,
                "payment_test_not_configured",
                "Test payment secret must contain at least 32 characters",
            )
        return config.payment_test_secret.encode()
    if config.demo_mode:
        return hmac.new(
            config.load_secret().encode(), b"holo-synthetic-payment-v1", hashlib.sha256
        ).digest()
    raise APIError(503, "payment_test_disabled", "Synthetic payments are disabled")


@router.post("/payments/test/simulate")
def simulate_payment(
    request: Request, db: DatabaseDep, config: ConfigDep, payload: SimulationInput
) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    if not config.demo_mode:
        raise APIError(
            404,
            "payment_simulation_disabled",
            "The buyer simulator is available only in isolated demo mode",
        )
    secret = payment_secret(config)
    with db.read() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE id=? AND user_id=?", (payload.order_id, auth["id"])
        ).fetchone()
        if not order or order["payment_method"] != "test" or order["status"] != "pending":
            raise APIError(409, "payment_not_pending", "A pending test-payment order is required")
        event = {
            "event_id": uuid.uuid4().hex,
            "order_id": order["id"],
            "amount_cents": order["total_cents"],
            "currency": order["currency"],
            "status": payload.outcome,
            "provider": "holo-synthetic-test",
            "created_at": timestamp(),
        }
    raw = canonical(event).encode()
    signature = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    return {
        "payload": event,
        "raw_body": raw.decode(),
        "signature": "sha256=" + signature,
        "notice": "Synthetic only; no charge or refund occurs",
    }


@router.post("/payments/test/webhook")
async def payment_webhook(request: Request, db: DatabaseDep, config: ConfigDep) -> dict:
    secret = payment_secret(config)
    raw = await request.body()
    supplied = request.headers.get("X-HOLO-Signature", "")
    expected = "sha256=" + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied, expected):
        raise APIError(401, "invalid_signature", "Webhook signature is invalid")
    try:
        payload = WebhookInput.model_validate_json(raw)
    except ValidationError as error:
        raise APIError(
            422, "invalid_webhook", "Webhook payload does not match the contract"
        ) from error
    payload_hash = digest(raw)
    expired = False
    result: dict | None = None
    with db.write() as conn:
        existing = conn.execute(
            "SELECT * FROM payment_events WHERE event_id=?", (payload.event_id,)
        ).fetchone()
        if existing:
            if not hmac.compare_digest(existing["payload_hash"], payload_hash):
                raise APIError(409, "event_id_reused", "Event ID was used for a different payload")
            result = {"received": True, "duplicate": True}
        else:
            order = conn.execute("SELECT * FROM orders WHERE id=?", (payload.order_id,)).fetchone()
            current = utcnow()
            if order and expire_order(conn, order, current):
                expired = True
            elif not order or order["payment_method"] != "test":
                raise APIError(
                    422, "order_mismatch", "Webhook order does not match a test-payment order"
                )
            elif (
                payload.amount_cents != order["total_cents"]
                or payload.currency != order["currency"]
            ):
                raise APIError(
                    422, "amount_mismatch", "Webhook amount or currency does not match the order"
                )
            elif order["status"] != "pending":
                raise APIError(409, "invalid_transition", "Order is not awaiting payment")
            else:
                now = timestamp(current)
                conn.execute(
                    "INSERT INTO payment_events(event_id, order_id, event_type, payload_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (payload.event_id, order["id"], payload.status, payload_hash, now),
                )
                if payload.status == "cancelled":
                    restock_order(conn, order, now)
                    changed = conn.execute(
                        "UPDATE orders SET status='cancelled', revision=revision+1, updated_at=? WHERE id=? AND status='pending' AND expires_at>?",
                        (now, order["id"], now),
                    ).rowcount
                else:
                    changed = conn.execute(
                        "UPDATE orders SET status='paid', provider_payment_id=?, paid_at=?, revision=revision+1, updated_at=? WHERE id=? AND status='pending' AND expires_at>?",
                        ("synthetic_" + payload.event_id, now, now, order["id"], now),
                    ).rowcount
                if changed != 1:
                    raise APIError(409, "invalid_transition", "Order changed concurrently")
                audit(
                    conn,
                    None,
                    "synthetic_payment_" + payload.status,
                    "order",
                    order["id"],
                    {"status": payload.status},
                )
                result = {"received": True, "duplicate": False, "status": payload.status}
    if expired:
        raise APIError(409, "order_expired", "Order reservation has expired")
    assert result is not None
    return result
