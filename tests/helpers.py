from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from urllib.parse import urlencode

ADDRESS = {
    "name": "Synthetic Buyer",
    "line1": "1 Example Street",
    "line2": "",
    "city": "Vilnius",
    "postal_code": "LT-01000",
    "country": "LT",
}


def login(client, email="buyer@holo.test", password="HoloBuyer!2026"):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def add_to_cart(client, headers, variant_id=1, quantity=1):
    response = client.put(
        f"/api/cart/items/{variant_id}", json={"quantity": quantity}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def make_quote(client, headers, shipping_method_id=1, payment_method="test", country="LT"):
    address = {**ADDRESS, "country": country}
    response = client.post(
        "/api/checkout/quote",
        json={
            "address": address,
            "shipping_method_id": shipping_method_id,
            "payment_method": payment_method,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_order(client, headers, variant_id=1, quantity=1, key=None, payment_method="test"):
    add_to_cart(client, headers, variant_id, quantity)
    quote = make_quote(client, headers, payment_method=payment_method)
    payload = {
        "quote_id": quote["id"],
        "quote_hash": quote["quote_hash"],
        "idempotency_key": key or uuid.uuid4().hex,
    }
    response = client.post("/api/checkout/orders", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json(), quote, payload


def simulate_webhook(client, headers, order_id, outcome="paid"):
    simulation = client.post(
        "/api/payments/test/simulate",
        json={"order_id": order_id, "outcome": outcome},
        headers=headers,
    )
    assert simulation.status_code == 200, simulation.text
    value = simulation.json()
    response = client.post(
        "/api/payments/test/webhook",
        content=value["raw_body"],
        headers={"Content-Type": "application/json", "X-HOLO-Signature": value["signature"]},
    )
    return response, value


def telegram_init_data(bot_token, user_id=900001, auth_date=None, first_name="Synthetic"):
    issued = int(time.time()) if auth_date is None else auth_date
    user = json.dumps(
        {"id": user_id, "first_name": first_name, "last_name": "Telegram"}, separators=(",", ":")
    )
    values = {"auth_date": str(issued), "user": user}
    check = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def signed_payment(config, **changes):
    payload = {
        "event_id": uuid.uuid4().hex,
        "order_id": 1,
        "amount_cents": 1,
        "currency": "EUR",
        "status": "paid",
        "provider": "holo-synthetic-test",
        "created_at": "2026-01-01T00:00:00Z",
    }
    payload.update(changes)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = (
        "sha256=" + hmac.new(config.payment_test_secret.encode(), raw, hashlib.sha256).hexdigest()
    )
    return raw, signature
