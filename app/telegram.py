from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import urllib.request
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .core import (
    COOKIE_NAME,
    APIError,
    Config,
    Contract,
    audit,
    authenticate,
    create_session,
    digest,
    hash_password,
    public_user,
    require_csrf,
    set_session_cookie,
    timestamp,
    utcnow,
)
from .deps import ConfigDep, DatabaseDep

router = APIRouter(prefix="/api")


class TelegramInitInput(Contract):
    init_data: str = Field(min_length=20, max_length=4096)


class TelegramConsentInput(Contract):
    enabled: bool


class TelegramModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class TelegramUser(TelegramModel):
    id: int = Field(gt=0, le=9223372036854775807)
    first_name: str = Field(default="Telegram User", max_length=80)
    last_name: str = Field(default="", max_length=80)


class TelegramChat(TelegramModel):
    id: int
    type: str = Field(pattern="^(private|group|supergroup|channel)$")


class TelegramMessage(TelegramModel):
    message_id: int = Field(gt=0)
    from_user: TelegramUser = Field(alias="from")
    chat: TelegramChat
    date: int = Field(ge=0)
    text: str = Field(default="", max_length=4096)


class TelegramUpdate(TelegramModel):
    update_id: int = Field(gt=0)
    message: TelegramMessage | None = None


def verified_init_data(
    init_data: str, bot_token: str, now: int | None = None
) -> tuple[dict[str, Any], str]:
    if not bot_token:
        raise APIError(503, "telegram_not_configured", "Telegram login is not configured")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=32)
        keys = [key for key, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate fields")
        values = dict(pairs)
        supplied = values.pop("hash")
        if not re.fullmatch(r"[0-9a-f]{64}", supplied):
            raise ValueError("Invalid hash")
        auth_date = int(values["auth_date"])
        user = json.loads(values["user"])
        telegram_user = TelegramUser.model_validate(user)
    except (ValueError, KeyError, json.JSONDecodeError) as error:
        raise APIError(401, "invalid_init_data", "Telegram initData is malformed") from error
    current = int(utcnow().timestamp()) if now is None else now
    if abs(current - auth_date) > 300 or auth_date > current + 60:
        raise APIError(401, "init_data_expired", "Telegram initData has expired")
    check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied, expected):
        raise APIError(401, "invalid_init_data", "Telegram initData signature is invalid")
    scope = digest(("holo-telegram-init-v1\0" + bot_token).encode())
    replay_key = "init:" + scope + ":" + digest(supplied.encode())
    return telegram_user.model_dump(), replay_key


def verify_init_data(init_data: str, bot_token: str, now: int | None = None) -> dict[str, Any]:
    data, _ = verified_init_data(init_data, bot_token, now)
    return data


def telegram_user(conn: Any, data: dict[str, Any]) -> Any:
    telegram_id = str(data["id"])
    user = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if user:
        return user
    name = (data.get("first_name", "Telegram User") + " " + data.get("last_name", "")).strip()[:80]
    email = f"telegram-{telegram_id}@holo.invalid"
    now = timestamp()
    cursor = conn.execute(
        "INSERT INTO users(email, password_hash, name, role, telegram_id, created_at, updated_at) VALUES (?, ?, ?, 'customer', ?, ?, ?)",
        (
            email,
            hash_password(secrets.token_urlsafe(32)),
            name or "Telegram User",
            telegram_id,
            now,
            now,
        ),
    )
    return conn.execute("SELECT * FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()


@router.post("/auth/telegram")
def telegram_login(
    request: Request,
    response: Response,
    db: DatabaseDep,
    config: ConfigDep,
    payload: TelegramInitInput,
) -> dict:
    data, replay_key = verified_init_data(payload.init_data, config.telegram_bot_token)
    old_token = request.cookies.get(COOKIE_NAME)
    with db.write() as conn:
        upgrade = conn.execute(
            "SELECT value FROM app_metadata WHERE key='telegram_replay_upgrade_at'"
        ).fetchone()
        if upgrade and int(utcnow().timestamp()) - int(upgrade["value"]) <= 300:
            raise APIError(
                503,
                "telegram_replay_upgrade",
                "Telegram login is briefly unavailable while legacy replay records expire",
            )
        if conn.execute(
            "SELECT 1 FROM telegram_replays WHERE init_hash=?", (replay_key,)
        ).fetchone():
            raise APIError(401, "init_data_replayed", "Telegram initData has already been used")
        conn.execute("DELETE FROM telegram_replays WHERE expires_at<=?", (timestamp(),))
        conn.execute(
            "INSERT INTO telegram_replays(init_hash, expires_at) VALUES (?, ?)",
            (replay_key, timestamp(utcnow() + timedelta(days=1))),
        )
        if old_token:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (digest(old_token),))
        user = telegram_user(conn, data)
        if not user["active"]:
            raise APIError(403, "account_disabled", "This account is disabled")
        token, csrf, _ = create_session(conn, user["id"], config)
        result = public_user(user)
        audit(conn, user["id"], "telegram_login", "user", user["id"], {"result": "success"})
    set_session_cookie(request, response, token, config)
    return {
        "user": result,
        "csrf_token": csrf,
        "session_token": token,
        "token_type": "Bearer",
        "session_mode": "telegram-memory",
    }


@router.put("/me/telegram-consent")
def telegram_consent(request: Request, db: DatabaseDep, payload: TelegramConsentInput) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    if not auth["telegram_id"]:
        raise APIError(409, "telegram_not_linked", "Sign in with Telegram first")
    with db.write() as conn:
        conn.execute(
            "UPDATE users SET telegram_notifications=?, revision=revision+1, updated_at=? WHERE id=?",
            (int(payload.enabled), timestamp(), auth["id"]),
        )
        audit(
            conn,
            auth["id"],
            "telegram_consent_changed",
            "user",
            auth["id"],
            {"status": payload.enabled},
        )
    return {"enabled": payload.enabled}


@router.post("/telegram/webhook")
def telegram_webhook(
    request: Request, db: DatabaseDep, config: ConfigDep, payload: TelegramUpdate
) -> dict:
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not config.telegram_webhook_secret or not hmac.compare_digest(
        supplied, config.telegram_webhook_secret
    ):
        raise APIError(401, "invalid_webhook_secret", "Telegram webhook secret is invalid")
    update_key = "update:" + str(payload.update_id)
    with db.write() as conn:
        if conn.execute(
            "SELECT 1 FROM telegram_replays WHERE init_hash=?", (update_key,)
        ).fetchone():
            return {"ok": True, "duplicate": True}
        conn.execute(
            "INSERT INTO telegram_replays(init_hash, expires_at) VALUES (?, ?)",
            (update_key, timestamp(utcnow() + timedelta(days=1))),
        )
        message = payload.message
        if not message or message.chat.type != "private" or message.chat.id != message.from_user.id:
            return {"ok": True, "queued": False}
        data = message.from_user.model_dump()
        user = telegram_user(conn, data)
        command = message.text.split("@", 1)[0].strip().lower()
        if command == "/start":
            text = "Welcome to HOLO Commerce. Open the Mini App to shop; use /orders for recent order states."
        elif command == "/orders":
            rows = conn.execute(
                "SELECT order_number, status FROM orders WHERE user_id=? ORDER BY created_at DESC LIMIT 5",
                (user["id"],),
            ).fetchall()
            text = (
                "\n".join(f"{row['order_number']}: {row['status']}" for row in rows)
                if rows
                else "No orders yet."
            )
        elif command == "/help":
            text = "Commands: /start, /orders, /help. Notifications require separate opt-in in the app."
        else:
            return {"ok": True, "queued": False}
        conn.execute(
            "INSERT INTO notification_outbox(user_id, chat_id, message, created_at) VALUES (?, ?, ?, ?)",
            (user["id"], str(message.chat.id), text[:4096], timestamp()),
        )
        audit(conn, user["id"], "telegram_command", "user", user["id"], {"result": command})
    return {"ok": True, "queued": True, "duplicate": False}


@router.get("/admin/telegram/outbox")
def outbox(request: Request, db: DatabaseDep) -> dict:
    authenticate(request, db, ("owner", "staff", "viewer"))
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, user_id, status, created_at, sent_at, substr(message, 1, 160) AS message_preview FROM notification_outbox ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        return None


def send_live(config: Config, chat_id: str, message: str) -> bool:
    if not config.telegram_send_live or config.demo_mode or not config.telegram_bot_token:
        return False
    url = "https://api.telegram.org/bot" + config.telegram_bot_token + "/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": message[:4096]}, separators=(",", ":")).encode()
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(request, timeout=5) as response:
            result = json.loads(response.read(4096))
            return bool(result.get("ok"))
    except Exception:
        return False


@router.post("/admin/telegram/outbox/flush")
def flush_outbox(request: Request, db: DatabaseDep, config: ConfigDep) -> dict:
    auth = authenticate(request, db, ("owner", "staff"))
    require_csrf(request, auth)
    sent = 0
    failed = 0
    with db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM notification_outbox WHERE status='pending' ORDER BY id LIMIT 20"
        ).fetchall()
        pending = len(rows)
    if config.telegram_send_live and not config.demo_mode:
        for row in rows:
            if send_live(config, row["chat_id"], row["message"]):
                with db.write() as conn:
                    auth = authenticate(request, db, ("owner", "staff"), conn=conn)
                    conn.execute(
                        "UPDATE notification_outbox SET status='sent', sent_at=? WHERE id=? AND status='pending'",
                        (timestamp(), row["id"]),
                    )
                sent += 1
            else:
                with db.write() as conn:
                    auth = authenticate(request, db, ("owner", "staff"), conn=conn)
                    conn.execute(
                        "UPDATE notification_outbox SET status='failed' WHERE id=? AND status='pending'",
                        (row["id"],),
                    )
                failed += 1
    audit_target = {"count": sent}
    with db.write() as conn:
        auth = authenticate(request, db, ("owner", "staff"), conn=conn)
        audit(conn, auth["id"], "telegram_outbox_flushed", "outbox", "batch", audit_target)
    return {
        "pending": pending,
        "sent": sent,
        "failed": failed,
        "live_sender": "enabled-untested"
        if config.telegram_send_live and not config.demo_mode
        else "disabled",
    }
