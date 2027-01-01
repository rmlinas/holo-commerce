from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import timestamp, utcnow
from tests.helpers import (
    add_to_cart,
    create_order,
    login,
    make_quote,
    signed_payment,
    simulate_webhook,
)


def test_concurrentdifferent_users_cannot_oversell(app, client):
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE variants SET stock=1 WHERE id=1")
    with TestClient(app) as first, TestClient(app) as second:
        first_headers = login(first)
        second_headers = login(second, "other@holo.test", "HoloOther!2026")
        add_to_cart(first, first_headers)
        add_to_cart(second, second_headers)
        first_quote = make_quote(first, first_headers)
        second_quote = make_quote(second, second_headers)
        payloads = [
            (
                first,
                first_headers,
                {
                    "quote_id": first_quote["id"],
                    "quote_hash": first_quote["quote_hash"],
                    "idempotency_key": "concurrent-first-0001",
                },
            ),
            (
                second,
                second_headers,
                {
                    "quote_id": second_quote["id"],
                    "quote_hash": second_quote["quote_hash"],
                    "idempotency_key": "concurrent-second-0001",
                },
            ),
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(
                pool.map(
                    lambda item: item[0].post(
                        "/api/checkout/orders", json=item[2], headers=item[1]
                    ),
                    payloads,
                )
            )
        assert sorted(response.status_code for response in responses) == [201, 409]
        failure = next(response for response in responses if response.status_code == 409)
        assert failure.json()["error"]["code"] in {
            "inventory_conflict",
            "insufficient_stock",
            "quote_conflict",
        }
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM order_items").fetchone()[0] == 1


def test_same_idempotency_key_race_creates_one_order(app, client):
    with TestClient(app) as first, TestClient(app) as second:
        first_headers = login(first)
        second_headers = login(second)
        add_to_cart(first, first_headers, quantity=2)
        quote = make_quote(first, first_headers)
        payload = {
            "quote_id": quote["id"],
            "quote_hash": quote["quote_hash"],
            "idempotency_key": "same-key-race-0001",
        }
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(
                pool.map(
                    lambda item: item[0].post(
                        "/api/checkout/orders", json=payload, headers=item[1]
                    ),
                    [(first, first_headers), (second, second_headers)],
                )
            )
        assert [response.status_code for response in responses] == [201, 201]
        bodies = [response.json() for response in responses]
        assert bodies[0]["id"] == bodies[1]["id"]
        assert sorted(body["idempotent_replay"] for body in bodies) == [False, True]
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == 10


def test_webhook_signature_replay_amount_currency_and_order_checks(app, client, config):
    headers = login(client)
    order, _, _ = create_order(client, headers)
    response, simulation = simulate_webhook(client, headers, order["id"])
    assert response.status_code == 200, response.text
    replay = client.post(
        "/api/payments/test/webhook",
        content=simulation["raw_body"],
        headers={"Content-Type": "application/json", "X-HOLO-Signature": simulation["signature"]},
    )
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True
    assert (
        client.post(
            "/api/payments/test/webhook",
            content=simulation["raw_body"],
            headers={"Content-Type": "application/json", "X-HOLO-Signature": "sha256=" + "0" * 64},
        ).status_code
        == 401
    )
    second, _, _ = create_order(client, headers)
    raw, signature = signed_payment(
        config, order_id=second["id"], amount_cents=second["total"]["cents"] + 1
    )
    mismatch = client.post(
        "/api/payments/test/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-HOLO-Signature": signature},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "amount_mismatch"
    raw, signature = signed_payment(
        config, order_id=second["id"], amount_cents=second["total"]["cents"], currency="USD"
    )
    assert (
        client.post(
            "/api/payments/test/webhook",
            content=raw,
            headers={"Content-Type": "application/json", "X-HOLO-Signature": signature},
        ).status_code
        == 422
    )
    raw, signature = signed_payment(config, order_id=99999, amount_cents=1)
    assert (
        client.post(
            "/api/payments/test/webhook",
            content=raw,
            headers={"Content-Type": "application/json", "X-HOLO-Signature": signature},
        ).status_code
        == 422
    )
    assert client.get(f"/api/orders/{second['id']}").json()["status"] == "pending"
    reused = json.loads(simulation["raw_body"])
    reused["amount_cents"] = 1
    raw = json.dumps(reused, sort_keys=True, separators=(",", ":")).encode()
    import hashlib
    import hmac

    signature = (
        "sha256=" + hmac.new(config.payment_test_secret.encode(), raw, hashlib.sha256).hexdigest()
    )
    response = client.post(
        "/api/payments/test/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-HOLO-Signature": signature},
    )
    assert response.status_code in {409, 422}


def test_cancel_and_expiry_recovery_race_restores_exactly_once(app, client):
    for iteration in range(4):
        buyer_headers = login(client)
        order, _, _ = create_order(client, buyer_headers, key=f"expiry-race-{iteration}-0001")
        with client.app.state.db.read() as conn:
            initial = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] + 1
        with client.app.state.db.write() as conn:
            conn.execute(
                "UPDATE orders SET expires_at=? WHERE id=?",
                (timestamp(utcnow() - timedelta(seconds=1)), order["id"]),
            )
        with TestClient(app) as owner:
            owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
            with ThreadPoolExecutor(max_workers=2) as pool:
                cancel_future = pool.submit(
                    client.post, f"/api/orders/{order['id']}/cancel", json={}, headers=buyer_headers
                )
                recover_future = pool.submit(
                    owner.post, "/api/admin/orders/recover-expired", json={}, headers=owner_headers
                )
                cancel = cancel_future.result()
                recovered = recover_future.result()
            assert cancel.status_code in {200, 409}
            assert recovered.status_code == 200
        with client.app.state.db.read() as conn:
            current = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
            assert current["status"] in {"cancelled", "expired"}
            assert current["restocked_at"] is not None
            assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == initial


def test_payment_and_cancel_race_preserves_financial_invariants(app, client):
    headers = login(client)
    order, _, _ = create_order(client, headers)
    simulation = client.post(
        "/api/payments/test/simulate",
        json={"order_id": order["id"], "outcome": "paid"},
        headers=headers,
    ).json()
    with client.app.state.db.read() as conn:
        reserved_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        payment_future = pool.submit(
            client.post,
            "/api/payments/test/webhook",
            content=simulation["raw_body"],
            headers={
                "Content-Type": "application/json",
                "X-HOLO-Signature": simulation["signature"],
            },
        )
        cancel_future = pool.submit(
            client.post, f"/api/orders/{order['id']}/cancel", json={}, headers=headers
        )
        payment = payment_future.result()
        cancel = cancel_future.result()
    assert payment.status_code in {200, 409}
    assert cancel.status_code in {200, 409}
    assert not (payment.status_code == 200 and cancel.status_code == 200)
    with client.app.state.db.read() as conn:
        current = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
        stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
        assert (
            current["total_cents"]
            == current["subtotal_cents"] + current["shipping_cents"] + current["tax_cents"]
        )
        if current["status"] == "paid":
            assert stock == reserved_stock
            assert current["restocked_at"] is None
        else:
            assert current["status"] == "cancelled"
            assert stock == reserved_stock + 1
            assert current["restocked_at"] is not None


def test_database_rejects_financial_mutation_and_negative_stock(app, client):
    headers = login(client)
    order, _, _ = create_order(client, headers)
    with pytest.raises(sqlite3.IntegrityError):
        with client.app.state.db.write() as conn:
            conn.execute("UPDATE orders SET total_cents=1 WHERE id=?", (order["id"],))
    with pytest.raises(sqlite3.IntegrityError):
        with client.app.state.db.write() as conn:
            conn.execute(
                "UPDATE order_items SET line_total_cents=1 WHERE order_id=?", (order["id"],)
            )
    with pytest.raises(sqlite3.IntegrityError):
        with client.app.state.db.write() as conn:
            conn.execute("UPDATE variants SET stock=-1 WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        with client.app.state.db.write() as conn:
            conn.execute("UPDATE quotes SET payload='{}'")
