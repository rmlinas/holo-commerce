from __future__ import annotations

import argparse
import getpass
import json
import re
from pathlib import Path

from .core import Config, Database, audit, hash_password, timestamp
from .seed import DEMO_EMAILS, initialize


def initialize_owner(config: Config, database: Database, email: str, name: str) -> int:
    if config.env != "production" or config.demo_mode:
        raise RuntimeError("Owner initialization requires production mode with demo disabled")
    normalized_email = email.strip().lower()
    if not 3 <= len(normalized_email) <= 254 or not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized_email
    ):
        raise ValueError("Owner email must be valid and contain between 3 and 254 characters")
    if normalized_email in DEMO_EMAILS:
        raise ValueError("Demo identities are forbidden for owner initialization")
    normalized_name = name.strip()
    if not 1 <= len(normalized_name) <= 80:
        raise ValueError("Owner name must contain between 1 and 80 characters")
    initialize(database, False)
    with database.read() as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise RuntimeError("Owner initialization requires an empty user database and runs once")
    try:
        password = getpass.getpass("New owner password: ")
        confirmation = getpass.getpass("Repeat new owner password: ")
    except EOFError as error:
        raise ValueError("Password input is required") from error
    if password != confirmation:
        raise ValueError("Owner passwords do not match")
    if password != password.strip():
        raise ValueError("Owner password must not start or end with whitespace")
    if not 10 <= len(password) <= 128:
        raise ValueError("Owner password must contain between 10 and 128 characters")
    with database.write() as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise RuntimeError("Owner initialization requires an empty user database and runs once")
        now = timestamp()
        cursor = conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, 'owner', ?, ?)",
            (normalized_email, hash_password(password), normalized_name, now, now),
        )
        owner_id = cursor.lastrowid
        assert owner_id is not None
        audit(conn, owner_id, "owner_initialized", "user", owner_id, {"result": "success"})
    return owner_id


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.ops")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("migrate")
    subparsers.add_parser("check")
    owner = subparsers.add_parser("init-owner")
    owner.add_argument("--email", required=True)
    owner.add_argument("--name", required=True)
    backup = subparsers.add_parser("backup")
    backup.add_argument("destination", type=Path)
    restore = subparsers.add_parser("restore")
    restore.add_argument("source", type=Path)
    restore.add_argument("--yes", action="store_true")
    arguments = parser.parse_args()
    config = Config.from_env()
    config.load_secret()
    database = Database(config)
    if arguments.command == "migrate":
        initialize(database, config.demo_mode)
        print(json.dumps({"migrated": True, "path": str(database.path)}))
        return
    if arguments.command == "init-owner":
        try:
            owner_id = initialize_owner(config, database, arguments.email, arguments.name)
        except (RuntimeError, ValueError) as error:
            parser.exit(1, f"init-owner failed: {error}\n")
        print(json.dumps({"initialized": True, "owner_id": owner_id}))
        return
    if arguments.command == "backup":
        database.backup(arguments.destination)
        print(json.dumps({"backup": str(arguments.destination), "integrity": "ok"}))
        return
    if arguments.command == "restore":
        if not arguments.yes:
            parser.error("restore requires --yes and a stopped application")
        database.restore(arguments.source)
        database.migrate()
        print(json.dumps({"restored": str(arguments.source), "integrity": "ok"}))
        return
    database.migrate()
    with database.read() as conn:
        result = {
            "integrity": conn.execute("PRAGMA integrity_check").fetchone()[0],
            "migration_version": conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            ).fetchone()[0],
            "products": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0],
            "orders": conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        }
    print(json.dumps(result))
    if result["integrity"] != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
