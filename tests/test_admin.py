from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from tests.helpers import create_order, login


def test_roles_revoke_and_sensitive_routes(app, client):
    assert client.get("/api/admin/dashboard").status_code == 401
    customer_headers = login(client)
    assert client.get("/api/admin/dashboard", headers=customer_headers).status_code == 403
    with TestClient(app) as viewer:
        viewer_headers = login(viewer, "viewer@holo.test", "HoloViewer!2026")
        assert viewer.get("/api/admin/dashboard").status_code == 200
        assert (
            viewer.post(
                "/api/admin/categories",
                json={"name": "Forbidden", "description": ""},
                headers=viewer_headers,
            ).status_code
            == 403
        )
    with TestClient(app) as staff:
        staff_headers = login(staff, "staff@holo.test", "HoloStaff!2026")
        assert staff.get("/api/admin/dashboard").status_code == 200
        with TestClient(app) as owner:
            owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
            revoked = owner.patch(
                "/api/admin/staff/2",
                json={"active": False, "role": "staff", "expected_revision": 1},
                headers=owner_headers,
            )
            assert revoked.status_code == 200, revoked.text
            assert (
                owner.patch(
                    "/api/admin/staff/1",
                    json={"active": False, "role": "owner", "expected_revision": 1},
                    headers=owner_headers,
                ).status_code
                == 422
            )
        assert staff.get("/api/admin/dashboard").status_code == 401
        assert staff.post("/api/auth/logout", json={}, headers=staff_headers).status_code == 401


def test_catalog_crud_revisions_and_inactive_variant_visibility(app, client):
    headers = login(client, "owner@holo.test", "HoloDemo!2026")
    category = client.post(
        "/api/admin/categories",
        json={"name": "Synthetic Category", "description": "Test only"},
        headers=headers,
    )
    assert category.status_code == 201, category.text
    category_id = category.json()["id"]
    product = client.post(
        "/api/admin/products",
        json={
            "category_id": category_id,
            "name": "Synthetic Product",
            "description": "A complete synthetic product description.",
            "details": "Test details",
            "tags": ["test"],
            "image": "product.svg",
            "active": True,
            "variants": [
                {
                    "sku": "SYNTH-VAR-1",
                    "attributes": {"Size": "One"},
                    "price_cents": 1000,
                    "stock": 4,
                    "low_stock_threshold": 2,
                    "active": True,
                }
            ],
        },
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]
    variant_id = product.json()["variants"][0]["id"]
    stale = client.patch(
        f"/api/admin/variants/{variant_id}",
        json={
            "attributes": {"Size": "One"},
            "price_cents": 1100,
            "stock": 3,
            "low_stock_threshold": 2,
            "active": True,
            "expected_revision": 99,
        },
        headers=headers,
    )
    assert stale.status_code == 409
    updated = client.patch(
        f"/api/admin/variants/{variant_id}",
        json={
            "attributes": {"Size": "One"},
            "price_cents": 1100,
            "stock": 3,
            "low_stock_threshold": 2,
            "active": False,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    admin_product = client.get("/api/admin/products?q=Synthetic+Product").json()["items"][0]
    assert admin_product["variants"][0]["active"] is False
    assert client.get(f"/api/products/{product_id}").json()["product"]["variants"] == []


def test_order_fulfilment_filter_pagination_shipping_and_audit_append_only(app, client):
    buyer_headers = login(client)
    order, _, _ = create_order(client, buyer_headers, payment_method="manual")
    with TestClient(app) as owner:
        owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
        assert (
            owner.get("/api/admin/orders?q=HOLO-&status=pending&page=1&page_size=1").json()["total"]
            == 1
        )
        invalid = owner.patch(
            f"/api/admin/orders/{order['id']}/status",
            json={"status": "shipped", "expected_revision": 1},
            headers=owner_headers,
        )
        assert invalid.status_code == 409
        paid = owner.patch(
            f"/api/admin/orders/{order['id']}/status",
            json={"status": "paid", "expected_revision": 1},
            headers=owner_headers,
        )
        assert paid.status_code == 200, paid.text
        fulfilled = owner.patch(
            f"/api/admin/orders/{order['id']}/status",
            json={"status": "fulfilled", "expected_revision": 2},
            headers=owner_headers,
        )
        assert fulfilled.status_code == 200
        shipped = owner.patch(
            f"/api/admin/orders/{order['id']}/status",
            json={"status": "shipped", "expected_revision": 3},
            headers=owner_headers,
        )
        assert shipped.status_code == 200
        shipping = owner.patch(
            "/api/admin/shipping-methods/1",
            json={
                "name": "Standard tracked",
                "countries": ["LT", "LV", "EE"],
                "price_cents": 590,
                "tax_rate_bps": 2100,
                "estimated_days": "3-5 business days",
                "active": True,
                "expected_revision": 1,
            },
            headers=owner_headers,
        )
        assert shipping.status_code == 200
        audit = owner.get("/api/admin/audit")
        assert audit.status_code == 200
        assert any(row["action"] == "order_status_changed" for row in audit.json()["items"])
        with pytest.raises(sqlite3.IntegrityError):
            with app.state.db.write() as conn:
                conn.execute("UPDATE audit_log SET action='tampered' WHERE id=1")


def test_import_preview_apply_hash_and_transactional_rollback(app, client):
    headers = login(client, "owner@holo.test", "HoloDemo!2026")
    valid = "sku,product_name,category,price_cents,stock,description\nSYNTH-001,Synthetic Notebook,Accessories,1200,25,A recycled-paper notebook for synthetic catalog testing."
    with client.app.state.db.read() as conn:
        before = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    preview = client.post("/api/admin/import/preview", json={"csv_text": valid}, headers=headers)
    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == before
    conflict = client.post(
        "/api/admin/import/apply",
        json={"csv_text": valid + "\n", "preview_hash": preview.json()["preview_hash"]},
        headers=headers,
    )
    assert conflict.status_code == 409
    applied = client.post(
        "/api/admin/import/apply",
        json={"csv_text": valid, "preview_hash": preview.json()["preview_hash"]},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    invalid = "sku,product_name,category,price_cents,stock,description\nBAD,Bad Product,Accessories,-1,2,Invalid price row."
    bad_preview = client.post(
        "/api/admin/import/preview", json={"csv_text": invalid}, headers=headers
    ).json()
    assert bad_preview["valid"] is False
    assert (
        client.post(
            "/api/admin/import/apply",
            json={"csv_text": invalid, "preview_hash": bad_preview["preview_hash"]},
            headers=headers,
        ).status_code
        == 422
    )
    rollback_csv = "sku,product_name,category,price_cents,stock,description\nROLL-1,First Product,A B,100,1,First valid synthetic product row.\nROLL-2,Second Product,A-B,100,1,Second valid synthetic product row."
    rollback_preview = client.post(
        "/api/admin/import/preview", json={"csv_text": rollback_csv}, headers=headers
    ).json()
    with client.app.state.db.read() as conn:
        categories_before = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        products_before = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    rollback = client.post(
        "/api/admin/import/apply",
        json={"csv_text": rollback_csv, "preview_hash": rollback_preview["preview_hash"]},
        headers=headers,
    )
    assert rollback.status_code == 409, rollback.text
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == categories_before
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == products_before


def test_import_preview_revision_rejects_stale_stock_and_cancel_restores_unit(app, client):
    csv_text = "sku,product_name,category,price_cents,stock,description\nAUR-BLK,Aurora Wireless Headphones,Audio,12900,12,Comfortable wireless headphones for revision testing."
    with TestClient(app) as owner, TestClient(app) as buyer:
        owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
        buyer_headers = login(buyer)
        preview = owner.post(
            "/api/admin/import/preview", json={"csv_text": csv_text}, headers=owner_headers
        )
        assert preview.status_code == 200
        assert preview.json()["valid"] is True
        order, _, _ = create_order(buyer, buyer_headers, key="csv-stale-reservation-0001")
        with app.state.db.read() as conn:
            reserved = conn.execute(
                "SELECT stock, revision, product_id FROM variants WHERE id=1"
            ).fetchone()
            other_stock = conn.execute("SELECT stock FROM variants WHERE id=2").fetchone()[0]
        assert reserved["stock"] == 11
        applied = owner.post(
            "/api/admin/import/apply",
            json={"csv_text": csv_text, "preview_hash": preview.json()["preview_hash"]},
            headers=owner_headers,
        )
        assert applied.status_code == 409, applied.text
        assert applied.json()["error"]["code"] == "preview_conflict"
        with app.state.db.read() as conn:
            current = conn.execute(
                "SELECT stock, revision, product_id FROM variants WHERE id=1"
            ).fetchone()
        assert current["stock"] == 11
        assert current["revision"] == reserved["revision"]
        cancelled = buyer.post(f"/api/orders/{order['id']}/cancel", json={}, headers=buyer_headers)
        assert cancelled.status_code == 200, cancelled.text
        with app.state.db.read() as conn:
            restored = conn.execute("SELECT stock, product_id FROM variants WHERE id=1").fetchone()
            assert restored["stock"] == 12
            assert restored["product_id"] == reserved["product_id"]
            assert (
                conn.execute("SELECT stock FROM variants WHERE id=2").fetchone()[0] == other_stock
            )


def test_import_apply_is_atomic_and_rejects_reserved_sku_reassignment(app, client):
    csv_text = "sku,product_name,category,price_cents,stock,description\nNEW-SKU,New Synthetic Product,New Category,100,4,A new synthetic product for atomic import testing.\nAUR-BLK,Nimbus Organic Cotton T-Shirt,Wearables,12900,11,Reserved SKU must not move products."
    with TestClient(app) as owner, TestClient(app) as buyer:
        owner_headers = login(owner, "owner@holo.test", "HoloDemo!2026")
        buyer_headers = login(buyer)
        order, _, _ = create_order(buyer, buyer_headers, key="csv-reserved-sku-move-0001")
        preview = owner.post(
            "/api/admin/import/preview", json={"csv_text": csv_text}, headers=owner_headers
        )
        assert preview.status_code == 200
        applied = owner.post(
            "/api/admin/import/apply",
            json={"csv_text": csv_text, "preview_hash": preview.json()["preview_hash"]},
            headers=owner_headers,
        )
        assert applied.status_code == 409, applied.text
        assert applied.json()["error"]["code"] == "reserved_sku_reassignment"
        with app.state.db.read() as conn:
            assert conn.execute("SELECT 1 FROM variants WHERE sku='NEW-SKU'").fetchone() is None
            assert (
                conn.execute("SELECT 1 FROM categories WHERE name='New Category'").fetchone()
                is None
            )
            reserved = conn.execute(
                "SELECT product_id, stock FROM variants WHERE sku='AUR-BLK'"
            ).fetchone()
            assert reserved["product_id"] == 1
            assert reserved["stock"] == 11
            assert conn.execute("SELECT stock FROM variants WHERE sku='NIM-S'").fetchone()[0] == 20
        cancelled = buyer.post(f"/api/orders/{order['id']}/cancel", json={}, headers=buyer_headers)
        assert cancelled.status_code == 200, cancelled.text
        with app.state.db.read() as conn:
            restored = conn.execute(
                "SELECT product_id, stock FROM variants WHERE sku='AUR-BLK'"
            ).fetchone()
            assert restored["product_id"] == 1
            assert restored["stock"] == 12


def test_export_excludes_customer_data_and_neutralizes_formulas(app, client):
    buyer_headers = login(client)
    order, _, _ = create_order(client, buyer_headers)
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE orders SET order_number=? WHERE id=?", ("=1+1", order["id"]))
    with TestClient(app) as owner:
        login(owner, "owner@holo.test", "HoloDemo!2026")
        response = owner.get("/api/admin/orders-export")
        assert response.status_code == 200
        text = response.text
        assert "buyer@holo.test" not in text
        assert "Example Street" not in text
        assert "'=1+1" in text
        assert response.headers["x-content-type-options"] == "nosniff"


def test_duplicate_slugs_are_controlled_conflicts(client):
    headers = login(client, "owner@holo.test", "HoloDemo!2026")
    first = client.post(
        "/api/admin/categories",
        json={"name": "Unique Category", "description": "First"},
        headers=headers,
    ).json()
    second = client.post(
        "/api/admin/categories",
        json={"name": "Other Category", "description": "Second"},
        headers=headers,
    ).json()
    duplicate_category = client.patch(
        f"/api/admin/categories/{second['id']}",
        json={
            "name": first["name"],
            "description": "Duplicate",
            "active": True,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert duplicate_category.status_code == 409
    assert duplicate_category.json()["error"]["code"] == "category_conflict"
    duplicate_product = client.patch(
        "/api/admin/products/2",
        json={
            "category_id": 2,
            "name": "Aurora Wireless Headphones",
            "description": "A valid duplicate product description.",
            "details": "Synthetic",
            "tags": ["test"],
            "image": "shirt.svg",
            "active": True,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert duplicate_product.status_code == 409
    assert duplicate_product.json()["error"]["code"] == "product_conflict"
    duplicate_shipping = client.patch(
        "/api/admin/shipping-methods/2",
        json={
            "name": "Standard tracked",
            "countries": ["LT"],
            "price_cents": 100,
            "tax_rate_bps": 2100,
            "estimated_days": "1 day",
            "active": True,
            "expected_revision": 1,
        },
        headers=headers,
    )
    assert duplicate_shipping.status_code == 409
    assert duplicate_shipping.json()["error"]["code"] == "shipping_conflict"
