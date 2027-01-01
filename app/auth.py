from __future__ import annotations

import re

from fastapi import APIRouter, Request, Response
from pydantic import Field

from .core import (
    COOKIE_NAME,
    APIError,
    Config,
    Contract,
    Database,
    authenticate,
    create_session,
    digest,
    hash_password,
    public_user,
    require_csrf,
    set_session_cookie,
    timestamp,
    verify_password,
)
from .deps import ConfigDep, DatabaseDep

router = APIRouter(prefix="/api")


class LoginInput(Contract):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=1, max_length=128)


class RegisterInput(Contract):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=10, max_length=128)


def login_response(
    request: Request, response: Response, db: Database, config: Config, email: str, password: str
) -> dict:
    email = email.lower()
    old_token = request.cookies.get(COOKIE_NAME)
    with db.write() as conn:
        if old_token:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (digest(old_token),))
        user = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not user or not user["active"] or not verify_password(password, user["password_hash"]):
            raise APIError(401, "invalid_credentials", "Email or password is incorrect")
        token, csrf, _ = create_session(conn, user["id"], config)
        result = public_user(user)
    set_session_cookie(request, response, token, config)
    return {"user": result, "csrf_token": csrf}


@router.post("/auth/login")
def login(
    request: Request, response: Response, db: DatabaseDep, config: ConfigDep, payload: LoginInput
) -> dict:
    return login_response(request, response, db, config, payload.email, payload.password)


@router.post("/auth/register", status_code=201)
def register(
    request: Request, response: Response, db: DatabaseDep, config: ConfigDep, payload: RegisterInput
) -> dict:
    email = payload.email.lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise APIError(422, "invalid_email", "Enter a valid email address")
    with db.write() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise APIError(409, "email_exists", "An account with this email already exists")
        now = timestamp()
        cursor = conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at, updated_at) VALUES (?, ?, ?, 'customer', ?, ?)",
            (email, hash_password(payload.password), payload.name, now, now),
        )
        user = conn.execute("SELECT * FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
        token, csrf, _ = create_session(conn, user["id"], config)
        result = public_user(user)
    set_session_cookie(request, response, token, config)
    return {"user": result, "csrf_token": csrf}


@router.get("/auth/me")
def me(request: Request, db: DatabaseDep) -> dict:
    auth = authenticate(request, db)
    return {"user": public_user(auth), "csrf_token": auth["csrf_token"]}


@router.get("/auth/session")
def optional_session(request: Request, db: DatabaseDep) -> dict:
    try:
        auth = authenticate(request, db)
    except APIError as error:
        if error.status_code != 401:
            raise
        return {"user": None, "csrf_token": None}
    return {"user": public_user(auth), "csrf_token": auth["csrf_token"]}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DatabaseDep) -> dict:
    auth = authenticate(request, db)
    require_csrf(request, auth)
    with db.write() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (auth["token_hash"],))
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, secure=db.config.secure_cookies, samesite="strict"
    )
    return {"logged_out": True}


@router.get("/config")
def public_config(config: ConfigDep) -> dict:
    return {
        "version": "1.0.0",
        "demo_mode": config.demo_mode,
        "telegram_configured": bool(config.telegram_bot_token),
        "ai_provider": "external-configured-untested"
        if config.ai_provider_url
        else "offline-deterministic-v1",
        "currency": "EUR",
        "limits": {
            "quote_minutes": config.quote_minutes,
            "reservation_minutes": config.reservation_minutes,
            "max_cart_items": 50,
            "max_quantity_per_variant": 99,
        },
    }
