from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parent.parent
COOKIE_NAME = "holo_session"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def timestamp(value: datetime | None = None) -> str:
    return (value or utcnow()).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value: Any) -> str:
    raw = value if isinstance(value, bytes) else canonical(value).encode()
    return hashlib.sha256(raw).hexdigest()


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:80] or secrets.token_hex(4)


@dataclass(slots=True)
class Config:
    env: str = "development"
    data_dir: Path = ROOT / ".data"
    demo_mode: bool = True
    secret_key: str = ""
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_send_live: bool = False
    payment_test_secret: str = ""
    ai_provider_url: str = ""
    ai_api_key: str = ""
    ai_allowed_hosts: tuple[str, ...] = ()
    session_hours: int = 12
    quote_minutes: int = 15
    reservation_minutes: int = 30

    def __post_init__(self) -> None:
        if self.env not in {"development", "test", "staging", "production"}:
            raise RuntimeError("HOLO_ENV must be development, test, staging or production")
        if self.env == "production" and self.demo_mode:
            raise RuntimeError("Demo mode is forbidden in production")
        if self.telegram_send_live and self.demo_mode:
            raise RuntimeError("Live Telegram sending is forbidden in demo mode")
        if not 1 <= self.session_hours <= 168:
            raise RuntimeError("Session lifetime must be between 1 and 168 hours")
        if not 1 <= self.quote_minutes <= 1440 or not 1 <= self.reservation_minutes <= 10080:
            raise RuntimeError("Quote and reservation lifetimes are outside safe bounds")

    @classmethod
    def from_env(cls) -> "Config":
        env = os.getenv("HOLO_ENV", "development")
        demo = (
            os.getenv("HOLO_DEMO_MODE", "true" if env == "development" else "false").lower()
            == "true"
        )
        if env == "production" and demo:
            raise RuntimeError("Demo mode is forbidden in production")
        data_dir = Path(os.getenv("HOLO_DATA_DIR", str(ROOT / ".data")))
        hosts = tuple(
            h.strip().lower()
            for h in os.getenv("HOLO_AI_ALLOWED_HOSTS", "").split(",")
            if h.strip()
        )
        return cls(
            env=env,
            data_dir=data_dir,
            demo_mode=demo,
            secret_key=os.getenv("HOLO_SECRET_KEY", ""),
            telegram_bot_token=os.getenv("HOLO_TELEGRAM_BOT_TOKEN", ""),
            telegram_webhook_secret=os.getenv("HOLO_TELEGRAM_WEBHOOK_SECRET", ""),
            telegram_send_live=os.getenv("HOLO_TELEGRAM_SEND_LIVE", "false").lower() == "true",
            payment_test_secret=os.getenv("HOLO_PAYMENTS_TEST_SECRET", ""),
            ai_provider_url=os.getenv("HOLO_AI_PROVIDER_URL", ""),
            ai_api_key=os.getenv("HOLO_AI_API_KEY", ""),
            ai_allowed_hosts=hosts,
            session_hours=int(os.getenv("HOLO_SESSION_HOURS", "12")),
            quote_minutes=int(os.getenv("HOLO_QUOTE_MINUTES", "15")),
            reservation_minutes=int(os.getenv("HOLO_RESERVATION_MINUTES", "30")),
        )

    @property
    def database_path(self) -> Path:
        return self.data_dir / "holo.db"

    @property
    def secure_cookies(self) -> bool:
        return self.env in {"staging", "production"}

    def load_secret(self) -> str:
        if self.secret_key:
            if len(self.secret_key) < 32:
                raise RuntimeError("HOLO_SECRET_KEY must contain at least 32 characters")
            return self.secret_key
        if self.env in {"staging", "production"}:
            raise RuntimeError("HOLO_SECRET_KEY is required in staging and production")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / ".session-secret"
        if path.exists():
            value = path.read_text().strip()
        else:
            value = secrets.token_urlsafe(48)
            path.write_text(value)
            path.chmod(0o600)
        self.secret_key = value
        return value


class Database:
    def __init__(self, config: Config):
        self.config = config
        self.path = config.database_path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self.connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
            for path in sorted((ROOT / "migrations").glob("*.sql")):
                version = int(path.name.split("_", 1)[0])
                if version in applied:
                    continue
                sql = path.read_text()
                try:
                    conn.executescript(
                        "BEGIN IMMEDIATE;\n"
                        + sql
                        + "\nINSERT INTO schema_migrations(version, applied_at) VALUES ("
                        + str(version)
                        + ", '"
                        + timestamp()
                        + "');\nCOMMIT;"
                    )
                except Exception:
                    conn.rollback()
                    raise
        finally:
            conn.close()

    def backup(self, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        source = self.connect()
        try:
            target = sqlite3.connect(temporary)
            try:
                source.backup(target)
                result = target.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise RuntimeError("Backup integrity check failed")
            finally:
                target.close()
            temporary.replace(destination)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            source.close()

    def restore(self, source: Path) -> None:
        if not source.is_file():
            raise FileNotFoundError(source)
        if source.resolve() == self.path.resolve():
            raise ValueError("Source and destination must differ")
        temporary = self.path.with_suffix(".restore.tmp")
        source_conn = sqlite3.connect(source)
        try:
            target = sqlite3.connect(temporary)
            try:
                source_conn.backup(target)
                if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Restore integrity check failed")
                versions = target.execute("SELECT version FROM schema_migrations").fetchall()
                if not versions:
                    raise RuntimeError("Backup has no migration history")
            finally:
                target.close()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.replace(self.path)
            for suffix in ("-wal", "-shm"):
                Path(str(self.path) + suffix).unlink(missing_ok=True)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            source_conn.close()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class APIError(HTTPException):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(status_code=status_code, detail={"code": code, "message": message})


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    rounds = 310000
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${value.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def public_user(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "role": row["role"],
        "telegram_linked": bool(row["telegram_id"]),
        "telegram_notifications": bool(row["telegram_notifications"]),
        "ai_consent": bool(row["ai_consent"]),
        "ai_retention_days": row["ai_retention_days"],
    }


def create_session(conn: sqlite3.Connection, user_id: int, config: Config) -> tuple[str, str, str]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    now = utcnow()
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (timestamp(now),))
    conn.execute(
        "INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
        (
            digest(token),
            user_id,
            csrf,
            timestamp(now),
            timestamp(now + timedelta(hours=config.session_hours)),
        ),
    )
    return token, csrf, digest(token)


def authenticate(
    request: Request,
    db: Database,
    roles: tuple[str, ...] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    authorization = request.headers.get("Authorization", "")
    token = (
        authorization[7:]
        if authorization.startswith("Bearer ")
        else request.cookies.get(COOKIE_NAME)
    )
    if not token:
        raise APIError(401, "authentication_required", "Sign in to continue")
    query = "SELECT u.*, s.csrf_token, s.token_hash, s.expires_at FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?"
    if conn is None:
        with db.read() as read_conn:
            row = read_conn.execute(query, (digest(token),)).fetchone()
    else:
        row = conn.execute(query, (digest(token),)).fetchone()
    if not row or not row["active"] or parse_time(row["expires_at"]) <= utcnow():
        raise APIError(401, "session_invalid", "Your session is invalid or expired")
    if roles and row["role"] not in roles:
        raise APIError(403, "forbidden", "Your role does not permit this action")
    return dict(row)


def require_csrf(request: Request, auth: dict[str, Any]) -> None:
    supplied = request.headers.get("X-CSRF-Token", "")
    if not supplied or not hmac.compare_digest(supplied, auth["csrf_token"]):
        raise APIError(403, "csrf_required", "A valid CSRF token is required")


def set_session_cookie(request: Request, response: Any, token: str, config: Config) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=config.session_hours * 3600,
        httponly=True,
        secure=config.secure_cookies,
        samesite="strict",
        path="/",
    )


def audit(
    conn: sqlite3.Connection,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: Any,
    detail: dict[str, Any] | None = None,
) -> None:
    safe_detail = {
        k: v
        for k, v in (detail or {}).items()
        if k in {"status", "revision", "sku", "count", "plan_hash", "result"}
    }
    conn.execute(
        "INSERT INTO audit_log(actor_id, action, entity_type, entity_id, detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (actor_id, action, entity_type, str(entity_id), canonical(safe_detail), timestamp()),
    )


def row_dict(row: sqlite3.Row | None) -> dict[str, Any]:
    return dict(row) if row else {}


def money(value: int) -> dict[str, Any]:
    return {"cents": value, "currency": "EUR", "formatted": f"€{value / 100:.2f}"}
