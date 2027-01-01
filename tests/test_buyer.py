from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from tests.helpers import add_to_cart, create_order, login, make_quote


def test_catalog_filter_sort_semantic_and_empty_results(client):
    response = client.get("/api/products?q=audio&category=audio&sort=price_asc")
    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["Aurora Wireless Headphones"]
    response = client.get("/api/products?semantic=true&q=music")
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "offline-deterministic-v1"
    assert payload["items"][0]["slug"] == "aurora-wireless-headphones"
    assert payload["items"][0]["semantic_score"] > 0
    assert client.get("/api/products?q=no-such-synthetic-product").json()["total"] == 0
    assert client.get("/api/products?min_price=500&max_price=100").status_code == 422
    detail = client.get("/api/products/1")
    assert detail.status_code == 200
    assert detail.json()["recommendations"]
    assert detail.json()["product"]["variants"][0]["price"]["cents"] == 12900


def test_registration_validation_csrf_and_account_isolation(app, client):
    weak = client.post(
        "/api/auth/register",
        json={"name": "Synthetic", "email": "new@holo.test", "password": "short"},
    )
    assert weak.status_code == 422
    extra = client.post(
        "/api/auth/register",
        json={
            "name": "Synthetic",
            "email": "new@holo.test",
            "password": "long-enough-password",
            "role": "owner",
        },
    )
    assert extra.status_code == 422
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Synthetic New",
            "email": "new@holo.test",
            "password": "long-enough-password",
        },
    )
    assert response.status_code == 201
    headers = {"X-CSRF-Token": response.json()["csrf_token"]}
    assert client.get("/api/cart").json()["items"] == []
    assert client.put("/api/cart/items/1", json={"quantity": 1}).status_code == 403
    add_to_cart(client, headers)
    with TestClient(app) as other:
        other_headers = login(other, "other@holo.test", "HoloOther!2026")
        assert other.get("/api/cart").json()["items"] == []
        assert other.get("/api/orders/1").status_code == 404
        assert (
            other.put(
                "/api/cart/items/1", json={"quantity": 1, "price_cents": 1}, headers=other_headers
            ).status_code
            == 422
        )


def test_server_totals_idempotent_retry_history_and_cancel_restocks(app, client):
    headers = login(client)
    with client.app.state.db.read() as conn:
        initial_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
    order, quote, payload = create_order(client, headers, quantity=2, key="buyer-retry-key-0001")
    assert quote["limits"]["reservation_minutes"] == 7
    assert order["subtotal"]["cents"] == 25800
    assert order["shipping_cost"]["cents"] == 490
    expected_tax = (25800 + 490) * 2100 // 10000
    assert abs(order["tax"]["cents"] - expected_tax) <= 1
    assert (
        order["total"]["cents"]
        == order["subtotal"]["cents"] + order["shipping_cost"]["cents"] + order["tax"]["cents"]
    )
    with client.app.state.db.read() as conn:
        assert (
            conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == initial_stock - 2
        )
    retry = client.post("/api/checkout/orders", json=payload, headers=headers)
    assert retry.status_code == 201
    assert retry.json()["id"] == order["id"]
    assert retry.json()["idempotent_replay"] is True
    with client.app.state.db.read() as conn:
        assert (
            conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == initial_stock - 2
        )
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    conflict = client.post(
        "/api/checkout/orders", json={**payload, "quote_id": str(uuid.uuid4())}, headers=headers
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    history = client.get("/api/orders?page=1&page_size=1")
    assert history.status_code == 200
    assert history.json()["total"] == 1
    with TestClient(app) as other:
        login(other, "other@holo.test", "HoloOther!2026")
        assert other.get(f"/api/orders/{order['id']}").status_code == 404
    cancelled = client.post(f"/api/orders/{order['id']}/cancel", json={}, headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == initial_stock
    assert (
        client.post(f"/api/orders/{order['id']}/cancel", json={}, headers=headers).status_code
        == 409
    )


def test_quote_conflict_requotes_current_server_price(app, client):
    buyer_headers = login(client)
    add_to_cart(client, buyer_headers)
    quote = make_quote(client, buyer_headers)
    with TestClient(app) as owner:
        owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
        changed = owner.patch(
            "/api/admin/variants/1",
            json={
                "attributes": {"Option": "Black"},
                "price_cents": 13100,
                "stock": 12,
                "low_stock_threshold": 5,
                "active": True,
                "expected_revision": 1,
            },
            headers=owner_headers,
        )
        assert changed.status_code == 200, changed.text
    payload = {
        "quote_id": quote["id"],
        "quote_hash": quote["quote_hash"],
        "idempotency_key": "quote-conflict-0001",
    }
    response = client.post("/api/checkout/orders", json=payload, headers=buyer_headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "quote_conflict"
    new_quote = make_quote(client, buyer_headers)
    assert new_quote["items"][0]["unit_price_cents"] == 13100
    assert new_quote["quote_hash"] != quote["quote_hash"]


def test_empty_cart_stock_and_shipping_limits(client):
    headers = login(client)
    response = client.post(
        "/api/checkout/quote",
        json={
            "address": {
                "name": "Synthetic",
                "line1": "1 Test Way",
                "line2": "",
                "city": "Vilnius",
                "postal_code": "LT-1",
                "country": "LT",
            },
            "shipping_method_id": 1,
            "payment_method": "test",
        },
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "cart_empty"
    assert (
        client.put("/api/cart/items/1", json={"quantity": 99}, headers=headers).status_code == 409
    )
    add_to_cart(client, headers, variant_id=3)
    response = client.post(
        "/api/checkout/quote",
        json={
            "address": {
                "name": "Synthetic",
                "line1": "1 Test Way",
                "line2": "",
                "city": "Riga",
                "postal_code": "LV-1",
                "country": "LV",
            },
            "shipping_method_id": 3,
            "payment_method": "manual",
        },
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "shipping_unavailable"
