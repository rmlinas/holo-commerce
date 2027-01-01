from __future__ import annotations

import json

from .core import Database, hash_password, timestamp

PRODUCTS = [
    (
        "Aurora Wireless Headphones",
        "audio",
        "aurora-wireless-headphones",
        "Comfortable wireless headphones with rich, balanced sound for focused work and daily listening.",
        "40 hour battery; multipoint Bluetooth; replaceable ear cushions",
        ["audio", "wireless", "music", "headphones"],
        "headphones.svg",
        [("AUR-BLK", "Black", 12900, 12), ("AUR-SLV", "Silver", 13900, 5)],
    ),
    (
        "Nimbus Organic Cotton T-Shirt",
        "wearables",
        "nimbus-organic-cotton-t-shirt",
        "A breathable everyday shirt made from soft organic cotton with a relaxed, unisex fit.",
        "100% organic cotton; pre-shrunk; machine washable",
        ["cotton", "shirt", "clothing", "organic"],
        "shirt.svg",
        [("NIM-S", "Small", 2900, 20), ("NIM-M", "Medium", 2900, 15), ("NIM-L", "Large", 2900, 0)],
    ),
    (
        "Terra Stoneware Mug",
        "home",
        "terra-stoneware-mug",
        "A hand-finished stoneware mug with a speckled glaze for slow morning coffee.",
        "350 ml; dishwasher safe; synthetic demo product",
        ["ceramic", "mug", "coffee", "kitchen"],
        "mug.svg",
        [("TER-NAT", "Natural", 2400, 30)],
    ),
    (
        "Orbit Fitness Band",
        "wearables",
        "orbit-fitness-band",
        "A lightweight activity band that tracks movement, sleep trends and daily goals.",
        "Water resistant; seven day battery; synthetic metrics only",
        ["fitness", "wearable", "health", "activity"],
        "band.svg",
        [("ORB-BLK", "Black", 7900, 8), ("ORB-BLU", "Blue", 7900, 3)],
    ),
    (
        "Lumen Minimal Desk Lamp",
        "home",
        "lumen-minimal-desk-lamp",
        "An adjustable LED desk lamp with warm and cool light for a calm workspace.",
        "Dimmable LED; USB-C power; two color temperatures",
        ["lighting", "desk", "lamp", "workspace"],
        "lamp.svg",
        [("LUM-WHT", "White", 5900, 10)],
    ),
    (
        "Drift Aluminium Laptop Stand",
        "accessories",
        "drift-aluminium-laptop-stand",
        "A stable, foldable laptop stand that raises your screen to a comfortable angle.",
        "Fits 10 to 17 inch laptops; recycled aluminium",
        ["laptop", "stand", "workspace", "aluminium"],
        "stand.svg",
        [("DRI-SLV", "Silver", 4900, 18)],
    ),
]


DEMO_EMAILS = (
    "owner@holo.test",
    "staff@holo.test",
    "viewer@holo.test",
    "buyer@holo.test",
    "other@holo.test",
)


def seed(db: Database) -> None:
    now = timestamp()
    with db.write() as conn:
        users = [
            ("owner@holo.test", "HoloDemo!2026", "Demo Owner", "owner"),
            ("staff@holo.test", "HoloStaff!2026", "Demo Staff", "staff"),
            ("viewer@holo.test", "HoloViewer!2026", "Demo Viewer", "viewer"),
            ("buyer@holo.test", "HoloBuyer!2026", "Synthetic Buyer", "customer"),
            ("other@holo.test", "HoloOther!2026", "Other Synthetic Buyer", "customer"),
        ]
        for email, password, name, role in users:
            conn.execute(
                "INSERT OR IGNORE INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (email, hash_password(password), name, role, now, now),
            )
        categories = [
            ("Audio", "audio", "Sound and listening"),
            ("Wearables", "wearables", "Clothing and personal devices"),
            ("Home", "home", "Calm, useful home goods"),
            ("Accessories", "accessories", "Workspace accessories"),
        ]
        for name, slug, description in categories:
            conn.execute(
                "INSERT OR IGNORE INTO categories(name, slug, description) VALUES (?, ?, ?)",
                (name, slug, description),
            )
        category_ids = {
            row["slug"]: row["id"] for row in conn.execute("SELECT id, slug FROM categories")
        }
        for name, category, slug, description, details, tags, image, variants in PRODUCTS:
            conn.execute(
                "INSERT OR IGNORE INTO products(category_id, name, slug, description, details, tags, image, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    category_ids[category],
                    name,
                    slug,
                    description,
                    details,
                    json.dumps(tags),
                    image,
                    now,
                    now,
                ),
            )
            product = conn.execute("SELECT id FROM products WHERE slug=?", (slug,)).fetchone()
            for sku, attribute, price, stock in variants:
                conn.execute(
                    "INSERT OR IGNORE INTO variants(product_id, sku, attributes, price_cents, stock, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (product["id"], sku, json.dumps({"Option": attribute}), price, stock, now, now),
                )
        shipping = [
            ("Standard tracked", ["LT", "LV", "EE"], 490, 2100, "3-5 business days"),
            ("Express tracked", ["LT", "LV", "EE"], 1290, 2100, "1-2 business days"),
            ("Pickup point", ["LT"], 0, 2100, "2-4 business days"),
        ]
        for name, countries, price, tax, estimate in shipping:
            conn.execute(
                "INSERT OR IGNORE INTO shipping_methods(name, countries, price_cents, tax_rate_bps, estimated_days) VALUES (?, ?, ?, ?, ?)",
                (name, json.dumps(countries), price, tax, estimate),
            )


def initialize(db: Database, demo_mode: bool) -> None:
    db.migrate()
    mode = "demo" if demo_mode else "production"
    with db.write() as conn:
        provenance = conn.execute(
            "SELECT value FROM app_metadata WHERE key='database_mode'"
        ).fetchone()
        if provenance is None:
            if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise RuntimeError(
                    "Database mode provenance is missing; use a fresh database or an explicit controlled migration"
                )
            conn.execute(
                "INSERT INTO app_metadata(key, value) VALUES ('database_mode', ?)", (mode,)
            )
        elif provenance["value"] != mode:
            raise RuntimeError(
                f"{provenance['value'].title()} database cannot be started in {mode} mode; use a fresh initialized database"
            )
        if not demo_mode:
            placeholders = ",".join("?" for _ in DEMO_EMAILS)
            if conn.execute(
                f"SELECT 1 FROM users WHERE email IN ({placeholders}) LIMIT 1", DEMO_EMAILS
            ).fetchone():
                raise RuntimeError("Demo accounts are forbidden in a non-demo database")
    if demo_mode:
        seed(db)
