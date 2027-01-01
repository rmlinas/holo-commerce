from __future__ import annotations

from typing import Any

from tests.helpers import ADDRESS, add_to_cart, create_order, login, make_quote, telegram_init_data

MONEY = {"cents", "currency", "formatted"}
USER = {
    "id",
    "email",
    "name",
    "role",
    "telegram_linked",
    "telegram_notifications",
    "ai_consent",
    "ai_retention_days",
}
VARIANT = {
    "id",
    "product_id",
    "sku",
    "attributes",
    "name",
    "price",
    "stock",
    "low_stock_threshold",
    "active",
    "revision",
}
PRODUCT = {
    "id",
    "category",
    "name",
    "slug",
    "description",
    "details",
    "tags",
    "image_url",
    "active",
    "revision",
    "variants",
    "min_price_cents",
    "total_stock",
}
ORDER = {
    "id",
    "order_number",
    "status",
    "currency",
    "subtotal",
    "shipping_cost",
    "tax",
    "total",
    "payment_method",
    "shipping_method_id",
    "items",
    "created_at",
    "updated_at",
    "expires_at",
    "paid_at",
    "revision",
}


def exact(value: dict[str, Any], keys: set[str], path: str = "response") -> None:
    assert isinstance(value, dict), path
    assert set(value) == keys, (
        f"{path}: unexpected={set(value) - keys}, missing={keys - set(value)}"
    )


def money(value: dict[str, Any], path: str) -> None:
    exact(value, MONEY, path)
    assert isinstance(value["cents"], int) and value["cents"] >= 0
    assert value["currency"] == "EUR"


def user(value: dict[str, Any], path: str) -> None:
    exact(value, USER, path)


def variant(value: dict[str, Any], path: str) -> None:
    exact(value, VARIANT, path)
    assert isinstance(value["attributes"], dict)
    money(value["price"], path + ".price")


def product(value: dict[str, Any], path: str) -> None:
    optional = {"semantic_score"} if "semantic_score" in value else set()
    exact(value, PRODUCT | optional, path)
    exact(value["category"], {"id", "name", "slug"}, path + ".category")
    assert isinstance(value["tags"], list) and isinstance(value["variants"], list)
    for index, item in enumerate(value["variants"]):
        variant(item, f"{path}.variants[{index}]")


def order(value: dict[str, Any], path: str) -> None:
    optional = {"address", "customer", "idempotent_replay"} & set(value)
    exact(value, ORDER | optional, path)
    for key in ("subtotal", "shipping_cost", "tax", "total"):
        money(value[key], f"{path}.{key}")
    for index, item in enumerate(value["items"]):
        exact(
            item,
            {"product_name", "variant_name", "sku", "quantity", "unit_price", "line_total"},
            f"{path}.items[{index}]",
        )
        assert isinstance(item["variant_name"], (dict, str))
        money(item["unit_price"], f"{path}.items[{index}].unit_price")
        money(item["line_total"], f"{path}.items[{index}].line_total")
    if "address" in value:
        exact(value["address"], set(ADDRESS), path + ".address")
    if "customer" in value:
        exact(value["customer"], {"email", "name"}, path + ".customer")


def admin_category(value: dict[str, Any], path: str) -> None:
    exact(value, {"id", "name", "slug", "description", "active", "revision"}, path)
    assert isinstance(value["active"], bool)


def admin_shipping(value: dict[str, Any], path: str) -> None:
    exact(
        value,
        {
            "id",
            "name",
            "countries",
            "price",
            "tax_rate_bps",
            "estimated_days",
            "active",
            "revision",
        },
        path,
    )
    money(value["price"], path + ".price")
    assert isinstance(value["active"], bool)


def plan(value: dict[str, Any], path: str) -> None:
    exact(value, {"id", "plan_hash", "status", "created_at", "expires_at", "plan"}, path)
    exact(
        value["plan"],
        {"version", "generator", "allowed_actions", "item_count", "items"},
        path + ".plan",
    )
    assert value["plan"]["allowed_actions"] == ["update_product_description"]
    for index, item in enumerate(value["plan"]["items"]):
        exact(
            item,
            {
                "action",
                "product_id",
                "expected_revision",
                "before",
                "after",
                "before_hash",
                "after_hash",
            },
            f"{path}.plan.items[{index}]",
        )


def assert_no_internal_fields(value: Any) -> None:
    forbidden = {
        "password",
        "password_hash",
        "token_hash",
        "address_json",
        "payload_hash",
        "detail_json",
        "init_data",
        "telegram_id",
        "provider_payment_id",
        "restocked_at",
    }
    if isinstance(value, dict):
        assert not forbidden & set(value), forbidden & set(value)
        for item in value.values():
            assert_no_internal_fields(item)
    elif isinstance(value, list):
        for item in value:
            assert_no_internal_fields(item)


def test_public_auth_and_catalog_response_contracts(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    exact(health.json(), {"status", "database", "migration_version", "demo_mode"}, "health")

    config = client.get("/api/config").json()
    exact(
        config,
        {"version", "demo_mode", "telegram_configured", "ai_provider", "currency", "limits"},
        "config",
    )
    exact(
        config["limits"],
        {"quote_minutes", "reservation_minutes", "max_cart_items", "max_quantity_per_variant"},
        "config.limits",
    )

    anonymous = client.get("/api/auth/session").json()
    exact(anonymous, {"user", "csrf_token"}, "anonymous_session")
    assert anonymous == {"user": None, "csrf_token": None}

    categories = client.get("/api/categories").json()
    exact(categories, {"items"}, "categories")
    for index, item in enumerate(categories["items"]):
        exact(item, {"id", "name", "slug", "description"}, f"categories[{index}]")

    catalog = client.get("/api/products?semantic=true&q=headphones")
    assert catalog.status_code == 200
    exact(
        catalog.json(),
        {"items", "total", "page", "page_size", "provider", "query"},
        "products",
    )
    for index, item in enumerate(catalog.json()["items"]):
        product(item, f"products[{index}]")

    detail = client.get("/api/products/1").json()
    exact(detail, {"product", "recommendations", "provider"}, "product_detail")
    product(detail["product"], "product_detail.product")
    for index, item in enumerate(detail["recommendations"]):
        product(item, f"product_detail.recommendations[{index}]")

    shipping = client.get("/api/shipping-methods").json()
    exact(shipping, {"items"}, "public_shipping")
    for index, item in enumerate(shipping["items"]):
        exact(
            item,
            {"id", "name", "countries", "price", "tax_rate_bps", "estimated_days"},
            f"public_shipping[{index}]",
        )
        money(item["price"], f"public_shipping[{index}].price")

    logged_in = client.post(
        "/api/auth/login", json={"email": "buyer@holo.test", "password": "HoloBuyer!2026"}
    )
    assert logged_in.status_code == 200
    exact(logged_in.json(), {"user", "csrf_token"}, "login")
    user(logged_in.json()["user"], "login.user")
    me = client.get("/api/auth/me").json()
    exact(me, {"user", "csrf_token"}, "me")
    user(me["user"], "me.user")
    assert_no_internal_fields(
        [health.json(), config, anonymous, categories, catalog.json(), detail, shipping, me]
    )


def test_cart_quote_order_payment_and_error_contracts(client):
    headers = login(client)
    cart = add_to_cart(client, headers)
    exact(cart, {"items", "subtotal", "total_quantity", "distinct_items"}, "cart")
    money(cart["subtotal"], "cart.subtotal")
    for index, item in enumerate(cart["items"]):
        exact(
            item,
            {
                "variant_id",
                "product_id",
                "product_name",
                "product_slug",
                "variant_name",
                "sku",
                "quantity",
                "stock",
                "available",
                "unit_price",
                "line_total",
            },
            f"cart.items[{index}]",
        )
        assert isinstance(item["variant_name"], dict)
        money(item["unit_price"], f"cart.items[{index}].unit_price")
        money(item["line_total"], f"cart.items[{index}].line_total")

    quote = make_quote(client, headers)
    exact(
        quote,
        {
            "version",
            "currency",
            "items",
            "address",
            "shipping",
            "payment_method",
            "subtotal_cents",
            "shipping_cents",
            "tax_cents",
            "total_cents",
            "id",
            "quote_hash",
            "expires_at",
            "subtotal",
            "shipping_cost",
            "tax",
            "total",
            "limits",
        },
        "quote",
    )
    exact(quote["address"], set(ADDRESS), "quote.address")
    exact(
        quote["shipping"],
        {"id", "name", "revision", "price_cents", "tax_rate_bps", "estimated_days"},
        "quote.shipping",
    )
    exact(
        quote["limits"],
        {"countries", "tax_rate_bps_max", "reservation_minutes", "live_tax_compliance"},
        "quote.limits",
    )
    for key in ("subtotal", "shipping_cost", "tax", "total"):
        money(quote[key], "quote." + key)
    for index, item in enumerate(quote["items"]):
        exact(
            item,
            {
                "variant_id",
                "product_id",
                "product_name",
                "variant_name",
                "sku",
                "quantity",
                "unit_price_cents",
                "line_total_cents",
                "product_revision",
            },
            f"quote.items[{index}]",
        )

    created = client.post(
        "/api/checkout/orders",
        json={
            "quote_id": quote["id"],
            "quote_hash": quote["quote_hash"],
            "idempotency_key": "response-contract-order-0001",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order(created.json(), "created_order")
    assert created.json()["idempotent_replay"] is False

    history = client.get("/api/orders").json()
    exact(history, {"items", "total", "page", "page_size"}, "order_history")
    for index, item in enumerate(history["items"]):
        order(item, f"order_history[{index}]")
        assert "address" not in item
    detail = client.get(f"/api/orders/{created.json()['id']}").json()
    order(detail, "order_detail")
    assert "address" in detail and "idempotent_replay" not in detail

    simulation = client.post(
        "/api/payments/test/simulate",
        json={"order_id": created.json()["id"], "outcome": "paid"},
        headers=headers,
    )
    assert simulation.status_code == 200
    exact(simulation.json(), {"payload", "raw_body", "signature", "notice"}, "simulation")
    exact(
        simulation.json()["payload"],
        {"event_id", "order_id", "amount_cents", "currency", "status", "provider", "created_at"},
        "simulation.payload",
    )
    paid = client.post(
        "/api/payments/test/webhook",
        content=simulation.json()["raw_body"],
        headers={
            "Content-Type": "application/json",
            "X-HOLO-Signature": simulation.json()["signature"],
        },
    )
    exact(paid.json(), {"received", "duplicate", "status"}, "payment_webhook")
    replay = client.post(
        "/api/payments/test/webhook",
        content=simulation.json()["raw_body"],
        headers={
            "Content-Type": "application/json",
            "X-HOLO-Signature": simulation.json()["signature"],
        },
    )
    exact(replay.json(), {"received", "duplicate"}, "payment_replay")

    missing = client.get("/api/orders/999999")
    assert missing.status_code == 404
    exact(missing.json(), {"error"}, "api_error")
    exact(missing.json()["error"], {"code", "message"}, "api_error.error")
    invalid = client.post(
        "/api/auth/login",
        json={"email": "buyer@holo.test", "password": "HoloBuyer!2026", "unknown": True},
    )
    assert invalid.status_code == 422
    exact(invalid.json()["error"], {"code", "message", "fields"}, "validation_error")
    for index, field in enumerate(invalid.json()["error"]["fields"]):
        exact(field, {"field", "type", "message"}, f"validation_error.fields[{index}]")
    assert_no_internal_fields([cart, quote, created.json(), history, detail, simulation.json()])


def test_admin_ai_telegram_and_export_response_contracts(app, client, config):
    buyer_headers = login(client)
    created, _, _ = create_order(
        client, buyer_headers, payment_method="manual", key="response-contract-admin-0001"
    )
    headers = login(client, "owner@holo.test", "HoloDemo!2026")

    category_response = client.post(
        "/api/admin/categories",
        json={"name": "Response Contract Category", "description": "Synthetic"},
        headers=headers,
    )
    assert category_response.status_code == 201
    admin_category(category_response.json(), "admin_category")
    categories = client.get("/api/admin/categories", headers=headers).json()
    exact(categories, {"items"}, "admin_categories")
    for index, item in enumerate(categories["items"]):
        admin_category(item, f"admin_categories[{index}]")

    variant_response = client.post(
        "/api/admin/products/1/variants",
        json={
            "sku": "CONTRACT-VARIANT-001",
            "attributes": {"Option": "Contract"},
            "price_cents": 1000,
            "stock": 2,
            "low_stock_threshold": 1,
            "active": True,
        },
        headers=headers,
    )
    assert variant_response.status_code == 201, variant_response.text
    variant(variant_response.json(), "created_variant")
    updated_variant = client.patch(
        f"/api/admin/variants/{variant_response.json()['id']}",
        json={
            "attributes": {"Option": "Updated"},
            "price_cents": 1100,
            "stock": 3,
            "low_stock_threshold": 1,
            "active": True,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert updated_variant.status_code == 200
    variant(updated_variant.json(), "updated_variant")

    products = client.get("/api/admin/products", headers=headers).json()
    exact(products, {"items", "total", "page", "page_size"}, "admin_products")
    for index, item in enumerate(products["items"]):
        product(item, f"admin_products[{index}]")

    shipping_response = client.post(
        "/api/admin/shipping-methods",
        json={
            "name": "Response Contract Shipping",
            "countries": ["LT"],
            "price_cents": 100,
            "tax_rate_bps": 0,
            "estimated_days": "1 day",
            "active": True,
        },
        headers=headers,
    )
    assert shipping_response.status_code == 201
    admin_shipping(shipping_response.json(), "created_shipping")
    updated_shipping = client.patch(
        f"/api/admin/shipping-methods/{shipping_response.json()['id']}",
        json={
            "name": "Response Contract Shipping",
            "countries": ["LT", "LV"],
            "price_cents": 200,
            "tax_rate_bps": 0,
            "estimated_days": "2 days",
            "active": True,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert updated_shipping.status_code == 200
    admin_shipping(updated_shipping.json(), "updated_shipping")
    shipping = client.get("/api/admin/shipping-methods", headers=headers).json()
    exact(shipping, {"items"}, "admin_shipping")
    for index, item in enumerate(shipping["items"]):
        admin_shipping(item, f"admin_shipping[{index}]")

    orders = client.get("/api/admin/orders", headers=headers).json()
    exact(orders, {"items", "total", "page", "page_size"}, "admin_orders")
    for index, item in enumerate(orders["items"]):
        order(item, f"admin_orders[{index}]")
        assert "customer" in item and "address" not in item
    admin_detail = client.get(f"/api/admin/orders/{created['id']}", headers=headers).json()
    order(admin_detail, "admin_order_detail")
    assert "customer" in admin_detail and "address" in admin_detail
    transitioned = client.patch(
        f"/api/admin/orders/{created['id']}/status",
        json={"status": "paid", "expected_revision": 1},
        headers=headers,
    )
    assert transitioned.status_code == 200
    order(transitioned.json(), "admin_order_transition")

    dashboard = client.get("/api/admin/dashboard", headers=headers).json()
    exact(
        dashboard,
        {"revenue", "counts", "recent_orders", "daily", "top_products", "low_stock"},
        "dashboard",
    )
    money(dashboard["revenue"], "dashboard.revenue")
    exact(
        dashboard["counts"],
        {
            "orders",
            "pending",
            "low_stock",
            "ai_searches",
            "ai_plans_pending",
            "ai_plans_applied",
            "consenting_users",
        },
        "dashboard.counts",
    )
    for index, item in enumerate(dashboard["recent_orders"]):
        order(item, f"dashboard.recent_orders[{index}]")
    for index, item in enumerate(dashboard["daily"]):
        exact(item, {"day", "orders", "revenue_cents"}, f"dashboard.daily[{index}]")
    for index, item in enumerate(dashboard["top_products"]):
        exact(
            item,
            {"product_name", "units", "revenue_cents"},
            f"dashboard.top_products[{index}]",
        )
    for index, item in enumerate(dashboard["low_stock"]):
        exact(
            item,
            {"sku", "stock", "low_stock_threshold", "name"},
            f"dashboard.low_stock[{index}]",
        )

    csv_text = "sku,product_name,category,price_cents,stock,description\nCONTRACT-CSV-001,Contract CSV Product,Accessories,1200,4,A synthetic product for response contract verification."
    preview = client.post(
        "/api/admin/import/preview", json={"csv_text": csv_text}, headers=headers
    ).json()
    exact(preview, {"preview_hash", "rows", "errors", "valid", "row_count"}, "import_preview")
    for index, item in enumerate(preview["rows"]):
        exact(
            item,
            {"sku", "product_name", "category", "price_cents", "stock", "description", "line"},
            f"import_preview.rows[{index}]",
        )
    applied = client.post(
        "/api/admin/import/apply",
        json={"csv_text": csv_text, "preview_hash": preview["preview_hash"]},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    exact(applied.json(), {"applied", "preview_hash"}, "import_apply")

    audit = client.get("/api/admin/audit", headers=headers).json()
    exact(audit, {"items", "total", "page", "page_size"}, "audit")
    for index, item in enumerate(audit["items"]):
        exact(
            item,
            {
                "id",
                "actor_id",
                "actor_email",
                "action",
                "entity_type",
                "entity_id",
                "detail",
                "created_at",
            },
            f"audit[{index}]",
        )
        assert set(item["detail"]) <= {
            "status",
            "revision",
            "sku",
            "count",
            "plan_hash",
            "result",
        }

    staff = client.get("/api/admin/staff", headers=headers).json()
    exact(staff, {"items"}, "staff")
    for index, item in enumerate(staff["items"]):
        exact(item, USER | {"active", "revision"}, f"staff[{index}]")

    plan_response = client.post(
        "/api/admin/ai/plans",
        json={"command": "Improve descriptions for products with fewer than 200 words"},
        headers=headers,
    )
    assert plan_response.status_code == 201, plan_response.text
    plan(plan_response.json(), "created_plan")
    plans = client.get("/api/admin/ai/plans", headers=headers).json()
    exact(plans, {"items"}, "plans")
    for index, item in enumerate(plans["items"]):
        plan(item, f"plans[{index}]")
    approved = client.post(
        f"/api/admin/ai/plans/{plan_response.json()['id']}/approve",
        json={"plan_hash": plan_response.json()["plan_hash"]},
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    plan(approved.json(), "approved_plan")

    update = {
        "update_id": 776601,
        "message": {
            "message_id": 1,
            "from": {"id": 900777, "first_name": "Synthetic"},
            "chat": {"id": 900777, "type": "private"},
            "date": 1,
            "text": "/start",
        },
    }
    bot = client.post(
        "/api/telegram/webhook",
        json=update,
        headers={"X-Telegram-Bot-Api-Secret-Token": config.telegram_webhook_secret},
    )
    assert bot.status_code == 200
    exact(bot.json(), {"ok", "queued", "duplicate"}, "telegram_bot")
    outbox = client.get("/api/admin/telegram/outbox", headers=headers).json()
    exact(outbox, {"items"}, "outbox")
    for index, item in enumerate(outbox["items"]):
        exact(
            item,
            {"id", "user_id", "status", "created_at", "sent_at", "message_preview"},
            f"outbox[{index}]",
        )
        assert len(item["message_preview"]) <= 160
    flushed = client.post("/api/admin/telegram/outbox/flush", json={}, headers=headers)
    assert flushed.status_code == 200
    exact(flushed.json(), {"pending", "sent", "failed", "live_sender"}, "outbox_flush")

    exported = client.get("/api/admin/orders-export", headers=headers)
    assert exported.status_code == 200
    assert exported.text.splitlines()[0] == "order_number,status,total_cents,currency,created_at"
    assert "buyer@holo.test" not in exported.text and "Example Street" not in exported.text
    assert_no_internal_fields(
        [
            category_response.json(),
            categories,
            variant_response.json(),
            updated_variant.json(),
            products,
            shipping_response.json(),
            updated_shipping.json(),
            shipping,
            orders,
            admin_detail,
            transitioned.json(),
            dashboard,
            preview,
            applied.json(),
            audit,
            staff,
            plan_response.json(),
            plans,
            approved.json(),
            outbox,
            flushed.json(),
        ]
    )


def test_telegram_identity_and_ai_privacy_response_contracts(client, config):
    response = client.post(
        "/api/auth/telegram",
        json={"init_data": telegram_init_data(config.telegram_bot_token, user_id=900778)},
    )
    assert response.status_code == 200, response.text
    exact(
        response.json(),
        {"user", "csrf_token", "session_token", "token_type", "session_mode"},
        "telegram_login",
    )
    user(response.json()["user"], "telegram_login.user")
    assert response.json()["token_type"] == "Bearer"
    assert response.json()["session_mode"] == "telegram-memory"
    headers = {"X-CSRF-Token": response.json()["csrf_token"]}

    telegram_consent = client.put(
        "/api/me/telegram-consent", json={"enabled": True}, headers=headers
    )
    exact(telegram_consent.json(), {"enabled"}, "telegram_consent")
    ai_consent = client.put(
        "/api/me/ai-consent", json={"enabled": True, "retention_days": 30}, headers=headers
    )
    exact(ai_consent.json(), {"enabled", "retention_days"}, "ai_consent")
    event = client.post(
        "/api/me/ai-events",
        json={"product_id": 1, "event_type": "view"},
        headers=headers,
    )
    exact(event.json(), {"recorded"}, "ai_event")
    recommendations = client.get("/api/me/recommendations", headers=headers).json()
    exact(recommendations, {"items", "personalized", "provider"}, "recommendations")
    for index, item in enumerate(recommendations["items"]):
        product(item, f"recommendations[{index}]")
    deleted = client.delete("/api/me/ai-data", headers=headers)
    exact(deleted.json(), {"deleted_events", "enabled"}, "ai_delete")
    not_recorded = client.post(
        "/api/me/ai-events",
        json={"product_id": 1, "event_type": "view"},
        headers=headers,
    )
    exact(not_recorded.json(), {"recorded", "reason"}, "ai_event_without_consent")
    assert_no_internal_fields(
        [
            response.json()["user"],
            telegram_consent.json(),
            ai_consent.json(),
            event.json(),
            recommendations,
            deleted.json(),
            not_recorded.json(),
        ]
    )
