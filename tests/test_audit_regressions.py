from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode

import pytest
from fastapi.testclient import TestClient

import app.admin as admin_module
from app.ai import provider_embeddings, provider_request
from app.core import APIError, Config, Database, digest, hash_password, timestamp, utcnow
from app.main import create_app
from app.seed import initialize
from tests.helpers import add_to_cart, create_order, login, make_quote, telegram_init_data


def test_demo_to_production_restart_refuses_startup(tmp_path):
    demo_config = Config(
        env="development",
        data_dir=tmp_path,
        demo_mode=True,
        secret_key="demo-secret-key-with-at-least-32-characters",
    )
    with TestClient(create_app(demo_config)) as demo:
        response = demo.post(
            "/api/auth/login",
            json={"email": "owner@holo.test", "password": "HoloDemo!2026"},
        )
        assert response.status_code == 200
        assert response.json()["user"]["role"] == "owner"
    production_config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-secret-key-with-32-characters",
    )
    with pytest.raises(RuntimeError) as error:
        with TestClient(create_app(production_config)):
            pass
    assert "demo" in str(error.value).lower()


def test_non_demo_startup_rejects_demo_accounts(tmp_path):
    config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-secret-key-with-32-characters",
    )
    database = Database(config)
    initialize(database, False)
    now = timestamp()
    with database.write() as conn:
        conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, 'owner', ?, ?)",
            (
                "owner@holo.test",
                hash_password("HoloDemo!2026"),
                "Demo Owner",
                now,
                now,
            ),
        )
    with pytest.raises(RuntimeError) as error:
        with TestClient(create_app(config, database)):
            pass
    assert "demo" in str(error.value).lower()


def test_legacy_database_without_provenance_fails_closed(tmp_path):
    demo_config = Config(
        env="development",
        data_dir=tmp_path,
        demo_mode=True,
        secret_key="demo-secret-key-with-at-least-32-characters",
    )
    database = Database(demo_config)
    initialize(database, True)
    with database.write() as conn:
        conn.execute("DELETE FROM app_metadata WHERE key='database_mode'")
    production_config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-secret-key-with-32-characters",
    )
    with pytest.raises(RuntimeError, match="provenance"):
        initialize(Database(production_config), False)


def test_telegram_replay_uses_verified_signature_not_raw_encoding(app, client, config):
    init_data = telegram_init_data(config.telegram_bot_token, user_id=900101)
    pairs = parse_qsl(init_data, keep_blank_values=True)
    reordered = urlencode(list(reversed(pairs)))
    percent_encoded = init_data.replace("%7B", "%7b").replace("%3A", "%3a")
    assert reordered != init_data
    assert percent_encoded != init_data
    first = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert first.status_code == 200, first.text
    for replay in (init_data, reordered, percent_encoded):
        response = client.post("/api/auth/telegram", json={"init_data": replay})
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "init_data_replayed"
    duplicate = init_data + "&" + urlencode([pairs[0]])
    response = client.post("/api/auth/telegram", json={"init_data": duplicate})
    assert response.status_code == 401
    other = telegram_init_data(config.telegram_bot_token, user_id=900102)
    other_reordered = urlencode(list(reversed(parse_qsl(other, keep_blank_values=True))))
    assert client.post("/api/auth/telegram", json={"init_data": other_reordered}).status_code == 200
    replay = client.post("/api/auth/telegram", json={"init_data": other})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "init_data_replayed"


def test_legacy_telegram_replay_migration_fails_closed(app, client, config, monkeypatch):
    init_data = telegram_init_data(config.telegram_bot_token, user_id=900103)
    with client.app.state.db.write() as conn:
        conn.execute("DROP INDEX orders_quote_id_unique")
        conn.execute("DROP TABLE app_metadata")
        conn.execute("DELETE FROM schema_migrations WHERE version=4")
        conn.execute(
            "INSERT INTO telegram_replays(init_hash, expires_at) VALUES (?, ?)",
            (digest(init_data.encode()), timestamp(utcnow() + timedelta(days=1))),
        )
    client.app.state.db.migrate()
    with client.app.state.db.write() as conn:
        conn.execute("INSERT INTO app_metadata(key, value) VALUES ('database_mode', 'demo')")
        upgrade = conn.execute(
            "SELECT value FROM app_metadata WHERE key='telegram_replay_upgrade_at'"
        ).fetchone()
        assert upgrade is not None
    reordered = urlencode(list(reversed(parse_qsl(init_data, keep_blank_values=True))))
    for candidate in (init_data, reordered):
        response = client.post("/api/auth/telegram", json={"init_data": candidate})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "telegram_replay_upgrade"
    later = utcnow() + timedelta(seconds=301)
    monkeypatch.setattr("app.telegram.utcnow", lambda: later)
    expired = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert expired.status_code == 401
    assert expired.json()["error"]["code"] == "init_data_expired"


@pytest.mark.parametrize(
    ("offset", "expected_status", "expected_http"),
    [(60, "paid", 200), (0, "expired", 409), (-1, "expired", 409)],
)
def test_manual_payment_enforces_expiry_deadline(
    app, client, monkeypatch, offset, expected_status, expected_http
):
    headers = login(client)
    order, _, _ = create_order(client, headers, payment_method="manual")
    with client.app.state.db.read() as conn:
        initial_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] + 1
    current = utcnow()
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE orders SET expires_at=? WHERE id=?",
            (timestamp(current + timedelta(seconds=offset)), order["id"]),
        )
    owner_headers = login(client, "owner@holo.test", "HoloDemo!2026")
    monkeypatch.setattr("app.admin.utcnow", lambda: current, raising=False)
    response = client.patch(
        f"/api/admin/orders/{order['id']}/status",
        json={"status": "paid", "expected_revision": 1},
        headers=owner_headers,
    )
    assert response.status_code == expected_http, response.text
    if expected_http == 409:
        assert response.json()["error"]["code"] == "order_expired"
    with client.app.state.db.read() as conn:
        current_order = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
        stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
    assert current_order["status"] == expected_status
    if expected_status == "paid":
        assert current_order["restocked_at"] is None
        assert stock == initial_stock - 1
    else:
        assert current_order["restocked_at"] is not None
        assert stock == initial_stock


@pytest.mark.parametrize(
    ("offset", "expected_status", "expected_http"),
    [(60, "paid", 200), (0, "expired", 409), (-1, "expired", 409)],
)
def test_webhook_expiry_commits_before_rejection_and_survives_restart(
    app, client, config, monkeypatch, offset, expected_status, expected_http
):
    headers = login(client)
    order, _, _ = create_order(client, headers)
    simulation = client.post(
        "/api/payments/test/simulate",
        json={"order_id": order["id"], "outcome": "paid"},
        headers=headers,
    ).json()
    with client.app.state.db.read() as conn:
        initial_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] + 1
    current = utcnow()
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE orders SET expires_at=? WHERE id=?",
            (timestamp(current + timedelta(seconds=offset)), order["id"]),
        )
    monkeypatch.setattr("app.commerce.utcnow", lambda: current)
    webhook_headers = {
        "Content-Type": "application/json",
        "X-HOLO-Signature": simulation["signature"],
    }
    response = client.post(
        "/api/payments/test/webhook", content=simulation["raw_body"], headers=webhook_headers
    )
    assert response.status_code == expected_http, response.text
    if expected_http == 409:
        assert response.json()["error"]["code"] == "order_expired"
    with client.app.state.db.read() as conn:
        current_order = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
        stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
    assert current_order["status"] == expected_status
    assert stock == (initial_stock - 1 if expected_status == "paid" else initial_stock)
    replay = client.post(
        "/api/payments/test/webhook", content=simulation["raw_body"], headers=webhook_headers
    )
    if expected_http == 200:
        assert replay.status_code == 200
        assert replay.json()["duplicate"] is True
    else:
        assert replay.status_code == 409
        assert current_order["restocked_at"] is not None
    restarted = create_app(config)
    with TestClient(restarted) as restarted_client:
        after_restart = restarted_client.post(
            "/api/payments/test/webhook",
            content=simulation["raw_body"],
            headers=webhook_headers,
        )
        assert after_restart.status_code == expected_http
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == stock
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1


@pytest.mark.parametrize(
    ("offset", "expected_status", "expected_http"),
    [(60, "cancelled", 200), (0, "expired", 409), (-1, "expired", 409)],
)
def test_cancel_enforces_expiry_deadline(
    app, client, monkeypatch, offset, expected_status, expected_http
):
    headers = login(client)
    order, _, _ = create_order(client, headers)
    with client.app.state.db.read() as conn:
        initial_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] + 1
    current = utcnow()
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE orders SET expires_at=? WHERE id=?",
            (timestamp(current + timedelta(seconds=offset)), order["id"]),
        )
    monkeypatch.setattr("app.commerce.utcnow", lambda: current)
    response = client.post(f"/api/orders/{order['id']}/cancel", json={}, headers=headers)
    assert response.status_code == expected_http, response.text
    if expected_http == 409:
        assert response.json()["error"]["code"] == "order_expired"
    with client.app.state.db.read() as conn:
        current_order = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
        stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0]
    assert current_order["status"] == expected_status
    assert current_order["restocked_at"] is not None
    assert stock == initial_stock


@pytest.mark.parametrize("mode", ["manual", "webhook"])
def test_due_payment_and_recovery_race_expires_and_restocks_once(app, client, mode):
    headers = login(client)
    order, _, _ = create_order(
        client, headers, payment_method="manual" if mode == "manual" else "test"
    )
    simulation = None
    if mode == "webhook":
        simulation = client.post(
            "/api/payments/test/simulate",
            json={"order_id": order["id"], "outcome": "paid"},
            headers=headers,
        ).json()
    with client.app.state.db.read() as conn:
        initial_stock = conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] + 1
    with client.app.state.db.write() as conn:
        conn.execute(
            "UPDATE orders SET expires_at=? WHERE id=?",
            (timestamp(utcnow() - timedelta(seconds=1)), order["id"]),
        )
    with TestClient(app) as owner:
        owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
        with ThreadPoolExecutor(max_workers=2) as pool:
            if mode == "manual":
                payment_future = pool.submit(
                    owner.patch,
                    f"/api/admin/orders/{order['id']}/status",
                    json={"status": "paid", "expected_revision": 1},
                    headers=owner_headers,
                )
            else:
                assert simulation is not None
                payment_future = pool.submit(
                    client.post,
                    "/api/payments/test/webhook",
                    content=simulation["raw_body"],
                    headers={
                        "Content-Type": "application/json",
                        "X-HOLO-Signature": simulation["signature"],
                    },
                )
            recovery_future = pool.submit(
                owner.post,
                "/api/admin/orders/recover-expired",
                json={},
                headers=owner_headers,
            )
            payment = payment_future.result()
            recovery = recovery_future.result()
        assert payment.status_code == 409, payment.text
        assert recovery.status_code == 200, recovery.text
        repeated = owner.post("/api/admin/orders/recover-expired", json={}, headers=owner_headers)
        assert repeated.status_code == 200
        assert repeated.json()["recovered"] == 0
    with client.app.state.db.read() as conn:
        current = conn.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
        assert current["status"] == "expired"
        assert current["revision"] == 2
        assert current["restocked_at"] is not None
        assert conn.execute("SELECT stock FROM variants WHERE id=1").fetchone()[0] == initial_stock
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action='order_expired' AND entity_id=?",
                (str(order["id"]),),
            ).fetchone()[0]
            == 1
        )


def test_old_quote_cannot_create_second_order_with_new_key(app, client, config):
    headers = login(client)
    order, quote, payload = create_order(
        client, headers, payment_method="manual", key="old-quote-original-0001"
    )
    add_to_cart(client, headers)
    reused = client.post(
        "/api/checkout/orders",
        json={**payload, "idempotency_key": "old-quote-reused-0001"},
        headers=headers,
    )
    assert reused.status_code == 409, reused.text
    assert reused.json()["error"]["code"] == "quote_reused"
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    restarted = create_app(config)
    with TestClient(restarted) as restarted_client:
        restarted_client.cookies.update(client.cookies)
        retry = restarted_client.post("/api/checkout/orders", json=payload, headers=headers)
        assert retry.status_code == 201, retry.text
        assert retry.json()["id"] == order["id"]
        assert retry.json()["idempotent_replay"] is True
        add_to_cart(restarted_client, headers)
        fresh_quote = make_quote(restarted_client, headers, payment_method="manual")
        assert fresh_quote["id"] != quote["id"]
        fresh = restarted_client.post(
            "/api/checkout/orders",
            json={
                "quote_id": fresh_quote["id"],
                "quote_hash": fresh_quote["quote_hash"],
                "idempotency_key": "fresh-quote-new-order-0001",
            },
            headers=headers,
        )
        assert fresh.status_code == 201, fresh.text
        assert fresh.json()["id"] != order["id"]


def test_concurrent_new_keys_cannot_consume_one_quote_twice(app, client):
    with TestClient(app) as first, TestClient(app) as second:
        first_headers = login(first)
        second_headers = login(second)
        add_to_cart(first, first_headers)
        quote = make_quote(first, first_headers, payment_method="manual")
        payloads = [
            {
                "quote_id": quote["id"],
                "quote_hash": quote["quote_hash"],
                "idempotency_key": key,
            }
            for key in ("shared-quote-race-a-0001", "shared-quote-race-b-0001")
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(
                pool.map(
                    lambda item: item[0].post(
                        "/api/checkout/orders", json=item[1], headers=item[2]
                    ),
                    [
                        (first, payloads[0], first_headers),
                        (second, payloads[1], second_headers),
                    ],
                )
            )
        assert sorted(response.status_code for response in responses) == [201, 409]
        failure = next(response for response in responses if response.status_code == 409)
        assert failure.json()["error"]["code"] == "quote_reused"
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(DISTINCT quote_id) FROM orders").fetchone()[0] == 1


def test_staff_revocation_is_checked_inside_order_write(app, client, monkeypatch):
    buyer_headers = login(client)
    order, _, _ = create_order(client, buyer_headers, payment_method="manual")
    staff_headers = login(client, "staff@holo.test", "HoloStaff!2026")
    original = admin_module.authenticate
    calls = 0

    def revoke_after_first(request, db, roles=None, conn=None):
        nonlocal calls
        if conn is not None:
            return original(request, db, roles, conn=conn)
        auth = original(request, db, roles)
        calls += 1
        if calls == 1:
            with db.write() as write:
                write.execute("UPDATE users SET active=0 WHERE email='staff@holo.test'")
        return auth

    monkeypatch.setattr(admin_module, "authenticate", revoke_after_first)
    response = client.patch(
        f"/api/admin/orders/{order['id']}/status",
        json={"status": "paid", "expected_revision": 1},
        headers=staff_headers,
    )
    assert response.status_code in {401, 403}, response.text
    with client.app.state.db.read() as conn:
        assert (
            conn.execute("SELECT status FROM orders WHERE id=?", (order["id"],)).fetchone()[0]
            == "pending"
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), "0.25", True, None])
def test_provider_embeddings_reject_invalid_members(config, monkeypatch, value):
    vector = [0.25] * 255 + [value]
    monkeypatch.setattr(
        "app.ai.provider_request",
        lambda *args, **kwargs: {"data": [{"embedding": vector}]},
    )
    with pytest.raises(APIError) as error:
        provider_embeddings(config, ["query"])
    assert error.value.status_code == 502
    assert isinstance(error.value.detail, dict)
    assert error.value.detail["code"] == "provider_invalid_response"


@pytest.mark.parametrize(
    "raw",
    [
        b"[]",
        b'{"data":[{"embedding":NaN}]}',
        b'{"data":[{"embedding":Infinity}]}',
        b"\xff",
    ],
)
def test_provider_request_rejects_malformed_json_utf8_and_non_finite_numbers(
    config, monkeypatch, raw
):
    provider = Config(
        env="test",
        data_dir=config.data_dir,
        demo_mode=True,
        secret_key=config.secret_key,
        ai_provider_url="https://api.example.com",
        ai_api_key="synthetic-provider-key",
        ai_allowed_hosts=("api.example.com",),
    )
    monkeypatch.setattr("app.ai.validate_provider", lambda config: "https://api.example.com")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return raw[:limit]

    class Opener:
        def open(self, request, timeout):
            return Response()

    monkeypatch.setattr("urllib.request.build_opener", lambda handler: Opener())
    with pytest.raises(APIError) as error:
        provider_request(provider, "/embeddings", {"input": ["query"]})
    assert error.value.status_code == 502


def test_provider_request_rejects_non_finite_outbound_json(config, monkeypatch):
    provider = Config(
        env="test",
        data_dir=config.data_dir,
        demo_mode=True,
        secret_key=config.secret_key,
        ai_provider_url="https://api.example.com",
        ai_api_key="synthetic-provider-key",
        ai_allowed_hosts=("api.example.com",),
    )
    monkeypatch.setattr("app.ai.validate_provider", lambda config: "https://api.example.com")
    with pytest.raises(APIError) as error:
        provider_request(provider, "/embeddings", {"input": [float("nan")]})
    assert error.value.status_code == 422
    assert isinstance(error.value.detail, dict)
    assert error.value.detail["code"] == "provider_invalid_payload"
