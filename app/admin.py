from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import ConfigDict, Field, field_validator

from .catalog import IMAGE_ALLOWLIST, PRODUCT_SELECT, serialize_many, variant_dict
from .commerce import expire_order, order_dict, recover_expired, restock_order
from .core import (
    APIError,
    Contract,
    audit,
    authenticate,
    canonical,
    digest,
    hash_password,
    money,
    public_user,
    require_csrf,
    slugify,
    timestamp,
    utcnow,
)
from .deps import DatabaseDep

router = APIRouter(prefix="/api/admin")
STAFF_ROLES = ("owner", "staff", "viewer")
WRITE_ROLES = ("owner", "staff")


class CategoryInput(Contract):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class CategoryUpdate(Contract):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    active: bool
    expected_revision: int = Field(ge=1)


class VariantInput(Contract):
    sku: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    attributes: dict[str, str]
    price_cents: int = Field(ge=0, le=100000000)
    stock: int = Field(ge=0, le=1000000)
    low_stock_threshold: int = Field(default=5, ge=0, le=10000)
    active: bool = True

    @field_validator("attributes")
    @classmethod
    def valid_attributes(cls, value: dict[str, str]) -> dict[str, str]:
        if not 1 <= len(value) <= 5 or any(
            not key.strip() or len(key) > 40 or len(item) > 80 for key, item in value.items()
        ):
            raise ValueError("Use one to five bounded option names and values")
        return value


class ProductInput(Contract):
    category_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    details: str = Field(default="", max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    image: str = Field(default="product.svg", max_length=80)
    active: bool = True
    variants: list[VariantInput] = Field(min_length=1, max_length=20)

    @field_validator("image")
    @classmethod
    def valid_image(cls, value: str) -> str:
        if value not in IMAGE_ALLOWLIST:
            raise ValueError("Image is not in the local asset allowlist")
        return value

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, value: list[str]) -> list[str]:
        if any(not 1 <= len(tag) <= 40 for tag in value):
            raise ValueError("Tags must contain 1 to 40 characters")
        return value


class ProductUpdate(Contract):
    category_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=10, max_length=2000)
    details: str = Field(default="", max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    image: str = Field(max_length=80)
    active: bool
    expected_revision: int = Field(ge=1)

    @field_validator("image")
    @classmethod
    def valid_image(cls, value: str) -> str:
        if value not in IMAGE_ALLOWLIST:
            raise ValueError("Image is not in the local asset allowlist")
        return value


class VariantUpdate(Contract):
    attributes: dict[str, str]
    price_cents: int = Field(ge=0, le=100000000)
    stock: int = Field(ge=0, le=1000000)
    low_stock_threshold: int = Field(ge=0, le=10000)
    active: bool
    expected_revision: int = Field(ge=1)

    @field_validator("attributes")
    @classmethod
    def valid_attributes(cls, value: dict[str, str]) -> dict[str, str]:
        if not 1 <= len(value) <= 5 or any(
            not key.strip() or len(key) > 40 or len(item) > 80 for key, item in value.items()
        ):
            raise ValueError("Use one to five bounded option names and values")
        return value


class StatusInput(Contract):
    status: Literal["paid", "fulfilled", "shipped", "cancelled"]
    expected_revision: int = Field(ge=1)


class ShippingInput(Contract):
    name: str = Field(min_length=1, max_length=80)
    countries: list[str] = Field(min_length=1, max_length=3)
    price_cents: int = Field(ge=0, le=10000000)
    tax_rate_bps: int = Field(ge=0, le=3000)
    estimated_days: str = Field(min_length=1, max_length=80)
    active: bool = True

    @field_validator("countries")
    @classmethod
    def valid_countries(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value) or any(
            country not in {"LT", "LV", "EE"} for country in value
        ):
            raise ValueError("Only distinct LT, LV and EE countries are supported")
        return value


class ShippingUpdate(ShippingInput):
    expected_revision: int = Field(ge=1)


class ImportInput(Contract):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    csv_text: str = Field(min_length=1, max_length=30000)


class ImportApply(ImportInput):
    preview_hash: str = Field(min_length=64, max_length=64, pattern="^[a-f0-9]{64}$")


class StaffInput(Contract):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=10, max_length=128)
    role: Literal["viewer", "staff"]


class StaffUpdate(Contract):
    active: bool
    role: Literal["viewer", "staff", "owner"]
    expected_revision: int = Field(ge=1)


def admin_product(conn: Any, row: Any) -> dict:
    return serialize_many(conn, [row], include_inactive=True)[0]


def category_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"],
        "active": bool(row["active"]),
        "revision": row["revision"],
    }


def shipping_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "countries": json.loads(row["countries"]),
        "price": money(row["price_cents"]),
        "tax_rate_bps": row["tax_rate_bps"],
        "estimated_days": row["estimated_days"],
        "active": bool(row["active"]),
        "revision": row["revision"],
    }


@router.get("/dashboard")
def dashboard(request: Request, db: DatabaseDep) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.write() as conn:
        authenticate(request, db, STAFF_ROLES, conn=conn)
        recover_expired(conn)
        revenue = conn.execute(
            "SELECT COALESCE(SUM(total_cents), 0) FROM orders WHERE status IN ('paid', 'fulfilled', 'shipped')"
        ).fetchone()[0]
        counts = {
            "orders": conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            "pending": conn.execute(
                "SELECT COUNT(*) FROM orders WHERE status='pending'"
            ).fetchone()[0],
            "low_stock": conn.execute(
                "SELECT COUNT(*) FROM variants WHERE active=1 AND stock<=low_stock_threshold"
            ).fetchone()[0],
            "ai_searches": conn.execute(
                "SELECT COUNT(*) FROM ai_events WHERE event_type='search'"
            ).fetchone()[0],
            "ai_plans_pending": conn.execute(
                "SELECT COUNT(*) FROM ai_plans WHERE status='pending'"
            ).fetchone()[0],
            "ai_plans_applied": conn.execute(
                "SELECT COUNT(*) FROM ai_plans WHERE status='applied'"
            ).fetchone()[0],
            "consenting_users": conn.execute(
                "SELECT COUNT(*) FROM users WHERE ai_consent=1"
            ).fetchone()[0],
        }
        recent = conn.execute(
            "SELECT o.*, u.email, u.name AS customer_name FROM orders o JOIN users u ON u.id=o.user_id ORDER BY o.created_at DESC LIMIT 5"
        ).fetchall()
        recent_items = [
            {
                **order_dict(conn, row, False),
                "customer": {"email": row["email"], "name": row["customer_name"]},
            }
            for row in recent
        ]
        daily = conn.execute(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS orders, SUM(total_cents) AS revenue_cents FROM orders WHERE status IN ('paid', 'fulfilled', 'shipped') GROUP BY day ORDER BY day DESC LIMIT 14"
        ).fetchall()
        top = conn.execute(
            "SELECT product_name, SUM(quantity) AS units, SUM(line_total_cents) AS revenue_cents FROM order_items GROUP BY product_name ORDER BY units DESC, product_name LIMIT 5"
        ).fetchall()
        low = conn.execute(
            "SELECT v.sku, v.stock, v.low_stock_threshold, p.name FROM variants v JOIN products p ON p.id=v.product_id WHERE v.active=1 AND v.stock<=v.low_stock_threshold ORDER BY v.stock, v.sku LIMIT 10"
        ).fetchall()
    return {
        "revenue": money(revenue),
        "counts": counts,
        "recent_orders": recent_items,
        "daily": [dict(row) for row in daily],
        "top_products": [dict(row) for row in top],
        "low_stock": [dict(row) for row in low],
    }


@router.get("/categories")
def admin_categories(request: Request, db: DatabaseDep) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.read() as conn:
        rows = conn.execute("SELECT * FROM categories ORDER BY name").fetchall()
    return {"items": [category_dict(row) for row in rows]}


@router.post("/categories", status_code=201)
def create_category(request: Request, db: DatabaseDep, payload: CategoryInput) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        try:
            cursor = conn.execute(
                "INSERT INTO categories(name, slug, description) VALUES (?, ?, ?)",
                (payload.name, slugify(payload.name), payload.description),
            )
        except Exception as error:
            raise APIError(
                409, "category_conflict", "Category name or slug already exists"
            ) from error
        audit(conn, auth["id"], "category_created", "category", cursor.lastrowid, {"revision": 1})
        row = conn.execute("SELECT * FROM categories WHERE id=?", (cursor.lastrowid,)).fetchone()
    return category_dict(row)


@router.patch("/categories/{category_id}")
def update_category(
    request: Request, db: DatabaseDep, category_id: int, payload: CategoryUpdate
) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        try:
            changed = conn.execute(
                "UPDATE categories SET name=?, slug=?, description=?, active=?, revision=revision+1 WHERE id=? AND revision=?",
                (
                    payload.name,
                    slugify(payload.name),
                    payload.description,
                    int(payload.active),
                    category_id,
                    payload.expected_revision,
                ),
            ).rowcount
        except sqlite3.IntegrityError as error:
            raise APIError(
                409, "category_conflict", "Category name or slug already exists"
            ) from error
        if changed != 1:
            raise APIError(409, "revision_conflict", "Category changed or does not exist")
        audit(
            conn,
            auth["id"],
            "category_updated",
            "category",
            category_id,
            {"revision": payload.expected_revision + 1},
        )
        row = conn.execute("SELECT * FROM categories WHERE id=?", (category_id,)).fetchone()
    return category_dict(row)


@router.get("/products")
def admin_products(
    request: Request,
    db: DatabaseDep,
    q: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.read() as conn:
        clause = ""
        params: list[Any] = []
        if q:
            clause = " WHERE p.name LIKE ? OR p.slug LIKE ? OR EXISTS (SELECT 1 FROM variants v WHERE v.product_id=p.id AND v.sku LIKE ?)"
            term = f"%{q}%"
            params = [term, term, term]
        total = conn.execute("SELECT COUNT(*) FROM products p" + clause, params).fetchone()[0]
        rows = conn.execute(
            PRODUCT_SELECT + clause + " ORDER BY p.updated_at DESC, p.id DESC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        items = serialize_many(conn, rows, include_inactive=True)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/products", status_code=201)
def create_product(request: Request, db: DatabaseDep, payload: ProductInput) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        if not conn.execute(
            "SELECT 1 FROM categories WHERE id=?", (payload.category_id,)
        ).fetchone():
            raise APIError(422, "category_not_found", "Category does not exist")
        now = timestamp()
        try:
            cursor = conn.execute(
                "INSERT INTO products(category_id, name, slug, description, details, tags, image, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    payload.category_id,
                    payload.name,
                    slugify(payload.name),
                    payload.description,
                    payload.details,
                    canonical(payload.tags),
                    payload.image,
                    int(payload.active),
                    now,
                    now,
                ),
            )
            product_id = cursor.lastrowid
            for variant in payload.variants:
                conn.execute(
                    "INSERT INTO variants(product_id, sku, attributes, price_cents, stock, low_stock_threshold, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        product_id,
                        variant.sku,
                        canonical(variant.attributes),
                        variant.price_cents,
                        variant.stock,
                        variant.low_stock_threshold,
                        int(variant.active),
                        now,
                        now,
                    ),
                )
        except Exception as error:
            raise APIError(409, "product_conflict", "Product slug or SKU already exists") from error
        audit(
            conn,
            auth["id"],
            "product_created",
            "product",
            product_id,
            {"count": len(payload.variants), "revision": 1},
        )
        row = conn.execute(PRODUCT_SELECT + " WHERE p.id=?", (product_id,)).fetchone()
        result = admin_product(conn, row)
    return result


@router.patch("/products/{product_id}")
def update_product(
    request: Request, db: DatabaseDep, product_id: int, payload: ProductUpdate
) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        try:
            changed = conn.execute(
                "UPDATE products SET category_id=?, name=?, slug=?, description=?, details=?, tags=?, image=?, active=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
                (
                    payload.category_id,
                    payload.name,
                    slugify(payload.name),
                    payload.description,
                    payload.details,
                    canonical(payload.tags),
                    payload.image,
                    int(payload.active),
                    timestamp(),
                    product_id,
                    payload.expected_revision,
                ),
            ).rowcount
        except sqlite3.IntegrityError as error:
            raise APIError(409, "product_conflict", "Product slug already exists") from error
        if changed != 1:
            raise APIError(409, "revision_conflict", "Product changed or does not exist")
        audit(
            conn,
            auth["id"],
            "product_updated",
            "product",
            product_id,
            {"revision": payload.expected_revision + 1},
        )
        row = conn.execute(PRODUCT_SELECT + " WHERE p.id=?", (product_id,)).fetchone()
        result = admin_product(conn, row)
    return result


@router.post("/products/{product_id}/variants", status_code=201)
def create_variant(
    request: Request, db: DatabaseDep, product_id: int, payload: VariantInput
) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        if not conn.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone():
            raise APIError(404, "product_not_found", "Product not found")
        try:
            cursor = conn.execute(
                "INSERT INTO variants(product_id, sku, attributes, price_cents, stock, low_stock_threshold, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    product_id,
                    payload.sku,
                    canonical(payload.attributes),
                    payload.price_cents,
                    payload.stock,
                    payload.low_stock_threshold,
                    int(payload.active),
                    timestamp(),
                    timestamp(),
                ),
            )
        except Exception as error:
            raise APIError(409, "sku_conflict", "SKU already exists") from error
        conn.execute(
            "UPDATE products SET revision=revision+1, updated_at=? WHERE id=?",
            (timestamp(), product_id),
        )
        audit(
            conn,
            auth["id"],
            "variant_created",
            "variant",
            cursor.lastrowid,
            {"sku": payload.sku, "revision": 1},
        )
        row = conn.execute("SELECT * FROM variants WHERE id=?", (cursor.lastrowid,)).fetchone()
    return variant_dict(row)


@router.patch("/variants/{variant_id}")
def update_variant(
    request: Request, db: DatabaseDep, variant_id: int, payload: VariantUpdate
) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        changed = conn.execute(
            "UPDATE variants SET attributes=?, price_cents=?, stock=?, low_stock_threshold=?, active=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (
                canonical(payload.attributes),
                payload.price_cents,
                payload.stock,
                payload.low_stock_threshold,
                int(payload.active),
                timestamp(),
                variant_id,
                payload.expected_revision,
            ),
        ).rowcount
        if changed != 1:
            raise APIError(409, "revision_conflict", "Variant changed or does not exist")
        row = conn.execute("SELECT * FROM variants WHERE id=?", (variant_id,)).fetchone()
        conn.execute(
            "UPDATE products SET revision=revision+1, updated_at=? WHERE id=?",
            (timestamp(), row["product_id"]),
        )
        audit(
            conn,
            auth["id"],
            "variant_updated",
            "variant",
            variant_id,
            {"sku": row["sku"], "revision": payload.expected_revision + 1},
        )
        result = variant_dict(row)
    return result


@router.get("/orders")
def admin_orders(
    request: Request,
    db: DatabaseDep,
    q: str = Query(default="", max_length=100),
    status: str = Query(
        default="", pattern="^(|pending|paid|fulfilled|shipped|cancelled|expired)$"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.write() as conn:
        authenticate(request, db, STAFF_ROLES, conn=conn)
        recover_expired(conn)
        clauses = ["1=1"]
        params: list[Any] = []
        if q:
            clauses.append("(o.order_number LIKE ? OR u.email LIKE ? OR u.name LIKE ?)")
            term = f"%{q}%"
            params.extend([term, term, term])
        if status:
            clauses.append("o.status=?")
            params.append(status)
        where = " AND ".join(clauses)
        total = conn.execute(
            "SELECT COUNT(*) FROM orders o JOIN users u ON u.id=o.user_id WHERE " + where, params
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT o.*, u.email, u.name AS customer_name FROM orders o JOIN users u ON u.id=o.user_id WHERE "
            + where
            + " ORDER BY o.created_at DESC, o.id DESC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        items = [
            {
                **order_dict(conn, row, False),
                "customer": {"email": row["email"], "name": row["customer_name"]},
            }
            for row in rows
        ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/orders/{order_id}")
def admin_order_detail(request: Request, db: DatabaseDep, order_id: int) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.read() as conn:
        row = conn.execute(
            "SELECT o.*, u.email, u.name AS customer_name FROM orders o JOIN users u ON u.id=o.user_id WHERE o.id=?",
            (order_id,),
        ).fetchone()
        if not row:
            raise APIError(404, "order_not_found", "Order not found")
        result = order_dict(conn, row)
        result["customer"] = {"email": row["email"], "name": row["customer_name"]}
        return result


@router.patch("/orders/{order_id}/status")
def update_order_status(
    request: Request, db: DatabaseDep, order_id: int, payload: StatusInput
) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    transitions = {
        ("pending", "paid"),
        ("pending", "cancelled"),
        ("paid", "fulfilled"),
        ("fulfilled", "shipped"),
    }
    expired = False
    result: dict | None = None
    with db.write() as conn:
        auth = authenticate(request, db, WRITE_ROLES, conn=conn)
        order = conn.execute(
            "SELECT o.*, u.telegram_id, u.telegram_notifications FROM orders o JOIN users u ON u.id=o.user_id WHERE o.id=?",
            (order_id,),
        ).fetchone()
        current = utcnow()
        if order and expire_order(conn, order, current):
            expired = True
        elif (
            not order
            or order["revision"] != payload.expected_revision
            or (order["status"], payload.status) not in transitions
        ):
            raise APIError(
                409, "invalid_transition", "Order state or revision does not allow this transition"
            )
        elif payload.status == "paid" and order["payment_method"] != "manual":
            raise APIError(
                409,
                "payment_provider_required",
                "Test orders must be paid through the signed synthetic webhook",
            )
        else:
            now = timestamp(current)
            if payload.status == "cancelled":
                restock_order(conn, order, now)
            changed = conn.execute(
                "UPDATE orders SET status=?, paid_at=CASE WHEN ?='paid' THEN ? ELSE paid_at END, revision=revision+1, updated_at=? WHERE id=? AND revision=? AND status=?",
                (
                    payload.status,
                    payload.status,
                    now,
                    now,
                    order_id,
                    payload.expected_revision,
                    order["status"],
                ),
            ).rowcount
            if changed != 1:
                raise APIError(409, "invalid_transition", "Order changed concurrently")
            if (
                payload.status == "shipped"
                and order["telegram_id"]
                and order["telegram_notifications"]
            ):
                conn.execute(
                    "INSERT INTO notification_outbox(user_id, chat_id, message, created_at) VALUES (?, ?, ?, ?)",
                    (
                        order["user_id"],
                        order["telegram_id"],
                        f"Order {order['order_number']} has shipped.",
                        now,
                    ),
                )
            audit(
                conn,
                auth["id"],
                "order_status_changed",
                "order",
                order_id,
                {"status": payload.status, "revision": payload.expected_revision + 1},
            )
            result = order_dict(
                conn, conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            )
    if expired:
        raise APIError(409, "order_expired", "Order reservation has expired")
    assert result is not None
    return result


@router.get("/shipping-methods")
def admin_shipping(request: Request, db: DatabaseDep) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.read() as conn:
        rows = conn.execute("SELECT * FROM shipping_methods ORDER BY id").fetchall()
    return {"items": [shipping_dict(row) for row in rows]}


@router.post("/shipping-methods", status_code=201)
def create_shipping(request: Request, db: DatabaseDep, payload: ShippingInput) -> dict:
    auth = authenticate(request, db, ("owner",))
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, ("owner",), conn=conn)
        try:
            cursor = conn.execute(
                "INSERT INTO shipping_methods(name, countries, price_cents, tax_rate_bps, estimated_days, active) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    payload.name,
                    canonical(payload.countries),
                    payload.price_cents,
                    payload.tax_rate_bps,
                    payload.estimated_days,
                    int(payload.active),
                ),
            )
        except Exception as error:
            raise APIError(
                409, "shipping_conflict", "Shipping method name already exists"
            ) from error
        audit(
            conn,
            auth["id"],
            "shipping_created",
            "shipping_method",
            cursor.lastrowid,
            {"revision": 1},
        )
        row = conn.execute(
            "SELECT * FROM shipping_methods WHERE id=?", (cursor.lastrowid,)
        ).fetchone()
    return shipping_dict(row)


@router.patch("/shipping-methods/{method_id}")
def update_shipping(
    request: Request, db: DatabaseDep, method_id: int, payload: ShippingUpdate
) -> dict:
    auth = authenticate(request, db, ("owner",))
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, ("owner",), conn=conn)
        try:
            changed = conn.execute(
                "UPDATE shipping_methods SET name=?, countries=?, price_cents=?, tax_rate_bps=?, estimated_days=?, active=?, revision=revision+1 WHERE id=? AND revision=?",
                (
                    payload.name,
                    canonical(payload.countries),
                    payload.price_cents,
                    payload.tax_rate_bps,
                    payload.estimated_days,
                    int(payload.active),
                    method_id,
                    payload.expected_revision,
                ),
            ).rowcount
        except sqlite3.IntegrityError as error:
            raise APIError(
                409, "shipping_conflict", "Shipping method name already exists"
            ) from error
        if changed != 1:
            raise APIError(409, "revision_conflict", "Shipping method changed or does not exist")
        audit(
            conn,
            auth["id"],
            "shipping_updated",
            "shipping_method",
            method_id,
            {"revision": payload.expected_revision + 1},
        )
        row = conn.execute("SELECT * FROM shipping_methods WHERE id=?", (method_id,)).fetchone()
    return shipping_dict(row)


def parse_import(csv_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    try:
        reader = csv.DictReader(io.StringIO(csv_text), strict=True)
        required = ["sku", "product_name", "category", "price_cents", "stock", "description"]
        if reader.fieldnames != required:
            return [], ["Expected exact header: " + ",".join(required)]
        source_rows = list(reader)
    except (csv.Error, UnicodeError) as error:
        return [], [f"Invalid CSV: {error}"]
    if not 1 <= len(source_rows) <= 100:
        return [], ["Import must contain between 1 and 100 rows"]
    rows = []
    seen = set()
    for index, raw in enumerate(source_rows, 2):
        if None in raw:
            errors.append(f"Line {index}: too many columns")
            continue
        row = {key: (raw.get(key) or "").strip() for key in required}
        row["line"] = index
        if any(
            "\x00" in value or len(value) > 2000 for value in row.values() if isinstance(value, str)
        ):
            errors.append(f"Line {index}: invalid or oversized value")
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", row["sku"]):
            errors.append(f"Line {index}: invalid SKU")
        if row["sku"] in seen:
            errors.append(f"Line {index}: duplicate SKU")
        seen.add(row["sku"])
        if (
            not row["product_name"]
            or len(row["product_name"]) > 120
            or not row["category"]
            or len(row["category"]) > 80
            or len(row["description"]) < 10
        ):
            errors.append(f"Line {index}: invalid name, category or description")
        try:
            price_cents = int(row["price_cents"])
            stock = int(row["stock"])
            if not 0 <= price_cents <= 100000000 or not 0 <= stock <= 1000000:
                raise ValueError
            row["price_cents"] = price_cents
            row["stock"] = stock
        except ValueError:
            errors.append(f"Line {index}: price or stock is outside allowed bounds")
        rows.append(row)
    return rows, errors


def import_revision_snapshot(conn: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    snapshot = []
    for row in rows:
        category = conn.execute(
            "SELECT id, revision FROM categories WHERE name=?", (row["category"],)
        ).fetchone()
        product = None
        if category:
            product = conn.execute(
                "SELECT id, category_id, revision FROM products WHERE name=? AND category_id=?",
                (row["product_name"], category["id"]),
            ).fetchone()
        variant = conn.execute(
            "SELECT id, product_id, revision, price_cents, stock FROM variants WHERE sku=?",
            (row["sku"],),
        ).fetchone()
        snapshot.append(
            {
                "category": dict(category) if category else None,
                "product": dict(product) if product else None,
                "variant": dict(variant) if variant else None,
            }
        )
    return snapshot


def import_preview_digest(conn: Any, csv_text: str, rows: list[dict[str, Any]]) -> str:
    return digest({"csv_text": csv_text, "revisions": import_revision_snapshot(conn, rows)})


@router.post("/import/preview")
def import_preview(request: Request, db: DatabaseDep, payload: ImportInput) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    rows, errors = parse_import(payload.csv_text)
    with db.read() as conn:
        preview_hash = import_preview_digest(conn, payload.csv_text, rows)
    return {
        "preview_hash": preview_hash,
        "rows": rows,
        "errors": errors,
        "valid": not errors,
        "row_count": len(rows),
    }


@router.post("/import/apply")
def import_apply(request: Request, db: DatabaseDep, payload: ImportApply) -> dict:
    auth = authenticate(request, db, WRITE_ROLES)
    require_csrf(request, auth)
    rows, errors = parse_import(payload.csv_text)
    if errors:
        raise APIError(422, "import_invalid", "Fix all preview errors before applying")
    try:
        with db.write() as conn:
            auth = authenticate(request, db, WRITE_ROLES, conn=conn)
            current_hash = import_preview_digest(conn, payload.csv_text, rows)
            if not hmac_compare(payload.preview_hash, current_hash):
                raise APIError(
                    409, "preview_conflict", "CSV or catalog revisions changed after preview"
                )
            for row in rows:
                category = conn.execute(
                    "SELECT id FROM categories WHERE name=?", (row["category"],)
                ).fetchone()
                if not category:
                    cursor = conn.execute(
                        "INSERT INTO categories(name, slug, description) VALUES (?, ?, 'Imported synthetic catalog')",
                        (row["category"], slugify(row["category"])),
                    )
                    category_id = cursor.lastrowid
                else:
                    category_id = category["id"]
                product = conn.execute(
                    "SELECT id FROM products WHERE name=? AND category_id=?",
                    (row["product_name"], category_id),
                ).fetchone()
                if not product:
                    cursor = conn.execute(
                        "INSERT INTO products(category_id, name, slug, description, details, tags, image, created_at, updated_at) VALUES (?, ?, ?, ?, '', '[]', 'product.svg', ?, ?)",
                        (
                            category_id,
                            row["product_name"],
                            slugify(row["product_name"] + " " + row["sku"]),
                            row["description"],
                            timestamp(),
                            timestamp(),
                        ),
                    )
                    product_id = cursor.lastrowid
                else:
                    product_id = product["id"]
                existing = conn.execute(
                    "SELECT id, product_id FROM variants WHERE sku=?", (row["sku"],)
                ).fetchone()
                if existing:
                    if existing["product_id"] != product_id:
                        reserved = conn.execute(
                            "SELECT 1 FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE oi.variant_id=? AND o.status='pending' AND o.restocked_at IS NULL LIMIT 1",
                            (existing["id"],),
                        ).fetchone()
                        if reserved:
                            raise APIError(
                                409,
                                "reserved_sku_reassignment",
                                "A reserved SKU cannot be moved to another product",
                            )
                    conn.execute(
                        "UPDATE variants SET product_id=?, price_cents=?, stock=?, revision=revision+1, updated_at=? WHERE id=?",
                        (product_id, row["price_cents"], row["stock"], timestamp(), existing["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO variants(product_id, sku, attributes, price_cents, stock, created_at, updated_at) VALUES (?, ?, '{}', ?, ?, ?, ?)",
                        (
                            product_id,
                            row["sku"],
                            row["price_cents"],
                            row["stock"],
                            timestamp(),
                            timestamp(),
                        ),
                    )
            audit(
                conn,
                auth["id"],
                "catalog_imported",
                "import",
                digest(payload.csv_text)[:16],
                {"count": len(rows), "result": "applied"},
            )
    except sqlite3.IntegrityError as error:
        raise APIError(
            409,
            "import_conflict",
            "Import conflicts with the existing catalog; no rows were applied",
        ) from error
    return {"applied": len(rows), "preview_hash": payload.preview_hash}


@router.get("/orders-export")
def export_orders(
    request: Request,
    db: DatabaseDep,
    status: str = Query(
        default="", pattern="^(|pending|paid|fulfilled|shipped|cancelled|expired)$"
    ),
) -> Response:
    authenticate(request, db, STAFF_ROLES)

    def safe(value: Any) -> str:
        text = str(value)
        return "'" + text if text.startswith(("=", "+", "-", "@")) else text

    with db.read() as conn:
        where = " WHERE status=?" if status else ""
        params = (status,) if status else ()
        rows = conn.execute(
            "SELECT order_number, status, total_cents, currency, created_at FROM orders"
            + where
            + " ORDER BY id LIMIT 5000",
            params,
        ).fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["order_number", "status", "total_cents", "currency", "created_at"])
    for row in rows:
        writer.writerow([safe(value) for value in tuple(row)])
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=holo-orders.csv",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/audit")
def audit_trail(
    request: Request,
    db: DatabaseDep,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> dict:
    authenticate(request, db, STAFF_ROLES)
    with db.read() as conn:
        total = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        rows = conn.execute(
            "SELECT a.*, u.email AS actor_email FROM audit_log a LEFT JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC LIMIT ? OFFSET ?",
            (page_size, (page - 1) * page_size),
        ).fetchall()
    items = []
    for row in rows:
        items.append(
            {
                "id": row["id"],
                "actor_id": row["actor_id"],
                "actor_email": row["actor_email"],
                "action": row["action"],
                "entity_type": row["entity_type"],
                "entity_id": row["entity_id"],
                "detail": json.loads(row["detail_json"]),
                "created_at": row["created_at"],
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/staff")
def list_staff(request: Request, db: DatabaseDep) -> dict:
    authenticate(request, db, ("owner",))
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM users WHERE role IN ('owner', 'staff', 'viewer') ORDER BY id"
        ).fetchall()
    return {
        "items": [
            {**public_user(row), "active": bool(row["active"]), "revision": row["revision"]}
            for row in rows
        ]
    }


@router.post("/staff", status_code=201)
def create_staff(request: Request, db: DatabaseDep, payload: StaffInput) -> dict:
    auth = authenticate(request, db, ("owner",))
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, ("owner",), conn=conn)
        try:
            cursor = conn.execute(
                "INSERT INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    payload.email.lower(),
                    hash_password(payload.password),
                    payload.name,
                    payload.role,
                    timestamp(),
                    timestamp(),
                ),
            )
        except Exception as error:
            raise APIError(409, "email_exists", "Email already exists") from error
        audit(conn, auth["id"], "staff_created", "user", cursor.lastrowid, {"revision": 1})
        row = conn.execute("SELECT * FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
    return {**public_user(row), "active": True, "revision": 1}


@router.patch("/staff/{user_id}")
def update_staff(request: Request, db: DatabaseDep, user_id: int, payload: StaffUpdate) -> dict:
    auth = authenticate(request, db, ("owner",))
    require_csrf(request, auth)
    with db.write() as conn:
        auth = authenticate(request, db, ("owner",), conn=conn)
        target = conn.execute(
            "SELECT * FROM users WHERE id=? AND role IN ('owner', 'staff', 'viewer')", (user_id,)
        ).fetchone()
        if not target or target["revision"] != payload.expected_revision:
            raise APIError(409, "revision_conflict", "Staff user changed or does not exist")
        if user_id == auth["id"] and not payload.active:
            raise APIError(422, "self_revocation", "You cannot revoke your own access")
        if target["role"] == "owner" and (not payload.active or payload.role != "owner"):
            owners = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='owner' AND active=1"
            ).fetchone()[0]
            if owners <= 1:
                raise APIError(422, "last_owner", "At least one active owner is required")
        conn.execute(
            "UPDATE users SET active=?, role=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (int(payload.active), payload.role, timestamp(), user_id, payload.expected_revision),
        )
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        audit(
            conn,
            auth["id"],
            "staff_access_changed",
            "user",
            user_id,
            {"status": payload.active, "revision": payload.expected_revision + 1},
        )
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return {**public_user(row), "active": bool(row["active"]), "revision": row["revision"]}


def hmac_compare(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left, right)
