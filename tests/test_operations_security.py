from __future__ import annotations

import os
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import Config, Database, hash_password, timestamp
from app.main import create_app
from app.seed import initialize
from tests.helpers import create_order, login


def test_real_migration_restart_backup_and_restore(app, client, config):
    headers = login(client)
    order, _, _ = create_order(client, headers, key="operations-restart-0001")
    with client.app.state.db.read() as conn:
        versions = [
            row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        assert versions == [1, 2, 3, 4]
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    backup = config.data_dir / "backups" / "holo.backup"
    client.app.state.db.backup(backup)
    assert backup.is_file()
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE products SET name='Changed after backup' WHERE id=1")
    client.app.state.db.restore(backup)
    with client.app.state.db.read() as conn:
        assert (
            conn.execute("SELECT name FROM products WHERE id=1").fetchone()[0]
            == "Aurora Wireless Headphones"
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM orders WHERE id=?", (order["id"],)).fetchone()[0]
            == 1
        )
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    restarted = create_app(config)
    with TestClient(restarted) as restarted_client:
        assert restarted_client.get("/api/health").json()["migration_version"] == 4
        assert restarted_client.get(f"/api/orders/{order['id']}").status_code == 401
        login(restarted_client)
        assert restarted_client.get(f"/api/orders/{order['id']}").status_code == 200
        with restarted.state.db.read() as conn:
            assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 4
    with pytest.raises(ValueError):
        client.app.state.db.restore(config.database_path)


def test_backup_failure_does_not_replace_live_database(config):
    db = Database(config)
    initialize(db, True)
    invalid = config.data_dir / "invalid.backup"
    sqlite3.connect(invalid).close()
    with pytest.raises(Exception):
        db.restore(invalid)
    assert not config.data_dir.joinpath("holo.restore.tmp").exists()
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 6


def test_body_rate_security_headers_and_safe_errors(client):
    large = client.post(
        "/api/auth/login", content=b"x" * 65537, headers={"Content-Type": "application/json"}
    )
    assert large.status_code == 413
    assert large.json()["error"]["code"] == "body_too_large"
    invalid = client.post(
        "/api/auth/login", content="{broken", headers={"Content-Type": "application/json"}
    )
    assert invalid.status_code == 422
    assert "traceback" not in invalid.text.lower()
    assert "internal_error" not in invalid.text
    for _ in range(30):
        client.post("/api/auth/login", json={"email": "missing@holo.test", "password": "synthetic"})
    limited = client.post(
        "/api/auth/login", json={"email": "missing@holo.test", "password": "synthetic"}
    )
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"
    storefront = client.get("/")
    assert "default-src 'self'" in storefront.headers["content-security-policy"]
    assert storefront.headers["x-content-type-options"] == "nosniff"
    assert storefront.headers["referrer-policy"] == "no-referrer"
    admin = client.get("/admin")
    assert admin.headers["x-frame-options"] == "DENY"


def test_cookie_password_and_production_demo_guards(client, config, monkeypatch):
    response = client.post(
        "/api/auth/login", json={"email": "buyer@holo.test", "password": "HoloBuyer!2026"}
    )
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie.lower() or "SameSite=strict" in cookie
    with client.app.state.db.read() as conn:
        encoded = conn.execute(
            "SELECT password_hash FROM users WHERE email='buyer@holo.test'"
        ).fetchone()[0]
        assert encoded.startswith("pbkdf2_sha256$310000$")
        assert "HoloBuyer!2026" not in encoded
    monkeypatch.setenv("HOLO_ENV", "production")
    monkeypatch.setenv("HOLO_DEMO_MODE", "true")
    with pytest.raises(RuntimeError):
        Config.from_env()


def test_sql_injection_is_data_and_tenant_isolation(app, client):
    response = client.get("/api/products", params={"q": "%' OR 1=1 --"})
    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert (
        client.post(
            "/api/auth/login", json={"email": "' OR 1=1 --@holo.test", "password": "synthetic"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "'OR'1'='1@holo.test", "password": "synthetic"}
        ).status_code
        == 401
    )
    headers = login(client)
    order, _, _ = create_order(client, headers)
    with TestClient(app) as other:
        login(other, "other@holo.test", "HoloOther!2026")
        assert other.get(f"/api/orders/{order['id']}").status_code == 404
        assert other.post(
            f"/api/orders/{order['id']}/cancel", json={}, headers={"X-CSRF-Token": "invalid"}
        ).status_code in {401, 403, 404}


def test_production_disables_synthetic_payment_and_invalid_environment(tmp_path):
    config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-test-secret-with-32-characters",
        payment_test_secret="production-payment-secret-32-characters",
    )
    database = Database(config)
    initialize(database, False)
    now = timestamp()
    with database.write() as conn:
        conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, 'owner', ?, ?)",
            (
                "owner@production.test",
                hash_password("ProductionOwner!2026"),
                "Synthetic Production Owner",
                now,
                now,
            ),
        )
    app = create_app(config, database)
    with TestClient(app, base_url="https://testserver") as client:
        headers = login(client, "owner@production.test", "ProductionOwner!2026")
        quote = client.post(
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
        assert quote.status_code == 403
        assert quote.json()["error"]["code"] == "test_payments_disabled"
        assert (
            client.post(
                "/api/payments/test/simulate",
                json={"order_id": 1, "outcome": "paid"},
                headers=headers,
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/payments/test/webhook",
                content="{}",
                headers={"X-HOLO-Signature": "sha256=" + "0" * 64},
            ).status_code
            == 503
        )
    with pytest.raises(RuntimeError):
        Config(env="prod", data_dir=tmp_path, demo_mode=False)


def run_owner_cli(
    data_dir: Path,
    password: str,
    email: str = "owner@production.test",
    env_name: str = "production",
    demo_mode: str = "false",
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", ""),
        "HOLO_ENV": env_name,
        "HOLO_DEMO_MODE": demo_mode,
        "HOLO_DATA_DIR": str(data_dir),
        "HOLO_SECRET_KEY": "production-owner-test-secret-with-32-characters",
    }
    candidate = Path(__file__).resolve().parent.parent
    return subprocess.run(
        [
            str(candidate / "holo"),
            "init-owner",
            "--email",
            email,
            "--name",
            "Synthetic Production Owner",
        ],
        cwd=candidate,
        env=env,
        input=f"{password}\n{password}\n",
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_owner_cli_initializes_once_on_empty_production_db(tmp_path):
    password = "SyntheticOwner!2027"
    database_path = tmp_path / "holo.db"
    assert not database_path.exists()
    first = run_owner_cli(tmp_path, password)
    assert first.returncode == 0, first.stderr
    assert '"initialized": true' in first.stdout
    assert password not in first.stdout + first.stderr
    with sqlite3.connect(database_path) as conn:
        user = conn.execute("SELECT email, password_hash, role FROM users").fetchone()
        assert user[0] == "owner@production.test"
        assert user[1].startswith("pbkdf2_sha256$310000$")
        assert password not in user[1]
        assert user[2] == "owner"
    second = run_owner_cli(tmp_path, "DifferentOwner!2027")
    assert second.returncode != 0
    assert "DifferentOwner!2027" not in second.stdout + second.stderr
    with sqlite3.connect(database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-owner-test-secret-with-32-characters",
    )
    with TestClient(create_app(config), base_url="https://testserver") as client:
        default = client.post(
            "/api/auth/login",
            json={"email": "owner@production.test", "password": "HoloDemo!2026"},
        )
        assert default.status_code == 401
        response = client.post(
            "/api/auth/login",
            json={"email": "owner@production.test", "password": password},
        )
        assert response.status_code == 200, response.text
        assert response.json()["user"]["role"] == "owner"
        assert client.post("/api/auth/bootstrap", json={}).status_code == 404


def test_owner_cli_rejects_non_production_and_demo_identities(tmp_path):
    non_production = run_owner_cli(
        tmp_path / "development", "SyntheticOwner!2027", env_name="development"
    )
    assert non_production.returncode != 0
    assert not (tmp_path / "development" / "holo.db").exists()
    demo_identity = run_owner_cli(
        tmp_path / "demo-identity", "SyntheticOwner!2027", email="owner@holo.test"
    )
    assert demo_identity.returncode != 0
    assert not (tmp_path / "demo-identity" / "holo.db").exists()


OWNER_EMAIL_255 = "a" * 243 + "@example.com"
OWNER_EMAIL_254 = "a" * 242 + "@example.com"


OWNER_EMAIL = "owner@production.test"
OWNER_PASSWORD = "SyntheticOwner!2027"


@pytest.mark.parametrize(
    ("invalid_email", "invalid_password", "normal_email", "normal_password", "reason"),
    [
        (OWNER_EMAIL_255, OWNER_PASSWORD, OWNER_EMAIL_254, OWNER_PASSWORD, "Owner email"),
        (OWNER_EMAIL, " " + OWNER_PASSWORD, OWNER_EMAIL, OWNER_PASSWORD, "whitespace"),
        (OWNER_EMAIL, OWNER_PASSWORD + " ", OWNER_EMAIL, OWNER_PASSWORD, "whitespace"),
        (OWNER_EMAIL, " " + OWNER_PASSWORD + " ", OWNER_EMAIL, OWNER_PASSWORD, "whitespace"),
        (OWNER_EMAIL, " " * 10, OWNER_EMAIL, OWNER_PASSWORD, "whitespace"),
        (OWNER_EMAIL, "a" * 9, OWNER_EMAIL, "Owner Pass", "10 and 128"),
        (OWNER_EMAIL, "a" * 129, OWNER_EMAIL, "a" * 128, "10 and 128"),
    ],
    ids=("email-255", "leading", "trailing", "both-edges", "whitespace-only", "short", "long"),
)
def test_owner_cli_rejects_mismatched_boundaries_then_allows_normal_init(
    tmp_path, invalid_email, invalid_password, normal_email, normal_password, reason
):
    assert len(OWNER_EMAIL_255) == 255
    assert len(OWNER_EMAIL_254) == 254
    invalid = run_owner_cli(tmp_path, invalid_password, email=invalid_email)
    assert invalid.returncode == 1
    assert reason in invalid.stderr
    database_path = tmp_path / "holo.db"
    if invalid_email == OWNER_EMAIL_255:
        assert not database_path.exists()
    if database_path.exists():
        with sqlite3.connect(database_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    normal = run_owner_cli(tmp_path, normal_password, email=f"  {normal_email.upper()}  ")
    assert normal.returncode == 0, normal.stderr
    assert normal_password not in normal.stdout + normal.stderr
    config = Config(
        env="production",
        data_dir=tmp_path,
        demo_mode=False,
        secret_key="production-owner-test-secret-with-32-characters",
    )
    with TestClient(create_app(config), base_url="https://testserver") as client:
        response = client.post(
            "/api/auth/login",
            json={"email": normal_email, "password": normal_password},
        )
        assert response.status_code == 200, response.text
        assert response.json()["user"]["email"] == normal_email
        assert response.json()["user"]["role"] == "owner"
        headers = {"X-CSRF-Token": response.json()["csrf_token"]}
        created = client.post(
            "/api/admin/categories",
            json={"name": "Owner Boundary", "description": "Owner API works"},
            headers=headers,
        )
        assert created.status_code == 201, created.text
