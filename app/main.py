from __future__ import annotations

import threading
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import admin, ai, auth, cart, catalog, commerce, telegram
from .core import ROOT, Config, Database, timestamp, utcnow
from .seed import initialize

STATIC = ROOT / "static"


class RateLimiter:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str, int], int] = {}
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int) -> bool:
        window = int(time.time()) // 60
        identity = (key, str(window), limit)
        with self.lock:
            self.values = {k: v for k, v in self.values.items() if k[1] == str(window)}
            current = self.values.get(identity, 0) + 1
            self.values[identity] = current
            return current <= limit


class BodyLimitMiddleware:
    def __init__(self, app: Any, maximum: int = 65536):
        self.app = app
        self.maximum = maximum

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        messages = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            messages.append(message)
            size += len(message.get("body", b""))
            if size > self.maximum:
                response = JSONResponse(
                    {
                        "error": {
                            "code": "body_too_large",
                            "message": "Request body exceeds 65536 bytes",
                        }
                    },
                    status_code=413,
                )
                await response(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        index = 0

        async def replay() -> dict:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay, send)


def error_content(exc: HTTPException) -> dict:
    detail = exc.detail
    if isinstance(detail, dict) and {"code", "message"}.issubset(detail):
        return {"error": detail}
    return {"error": {"code": "http_error", "message": str(detail)}}


def create_app(config: Config | None = None, database: Database | None = None) -> FastAPI:
    config = config or Config.from_env()
    db = database or Database(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config.load_secret()
        initialize(db, config.demo_mode)
        with db.write() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at<=?", (timestamp(),))
            conn.execute(
                "DELETE FROM ai_events WHERE julianday(created_at)<julianday('now', '-' || (SELECT ai_retention_days FROM users WHERE users.id=ai_events.user_id) || ' days')"
            )
            conn.execute("DELETE FROM telegram_replays WHERE expires_at<=?", (timestamp(),))
            conn.execute(
                "DELETE FROM quotes WHERE expires_at<=? AND id NOT IN (SELECT quote_id FROM orders)",
                (timestamp(),),
            )
            conn.execute(
                "DELETE FROM notification_outbox WHERE status IN ('sent', 'failed') AND created_at<=?",
                (timestamp(utcnow() - timedelta(days=30)),),
            )
        yield

    app = FastAPI(
        title="HOLO Commerce",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.config = config
    app.state.db = db
    app.state.rate_limiter = RateLimiter()
    app.add_middleware(BodyLimitMiddleware)

    @app.middleware("http")
    async def security(request: Request, call_next: Any) -> Any:
        path = request.url.path
        identity = request.client.host if request.client else "unknown"
        limiter = app.state.rate_limiter
        if path.startswith("/api/auth/"):
            allowed = limiter.hit(identity + ":auth", 30)
        elif path.startswith("/api/"):
            allowed = limiter.hit(identity + ":api", 600)
        else:
            allowed = True
        if not allowed:
            return JSONResponse(
                {"error": {"code": "rate_limited", "message": "Too many requests; retry later"}},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )
        sensitive_frame = path.startswith("/admin") or path.startswith("/api/admin")
        if sensitive_frame:
            response.headers["X-Frame-Options"] = "DENY"
        frame = (
            "'none'"
            if sensitive_frame
            else "'self' https://web.telegram.org https://*.telegram.org"
        )
        response.headers["Content-Security-Policy"] = (
            f"default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors {frame}; base-uri 'none'; form-action 'self'"
        )
        if config.env in {"staging", "production"}:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            error_content(exc), status_code=exc.status_code, headers=getattr(exc, "headers", None)
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "type": error["type"],
                "message": error["msg"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            {
                "error": {
                    "code": "validation_error",
                    "message": "Request contract validation failed",
                    "fields": errors,
                }
            },
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "The request could not be completed"}},
            status_code=500,
        )

    app.include_router(auth.router)
    app.include_router(catalog.router)
    app.include_router(cart.router)
    app.include_router(commerce.router)
    app.include_router(ai.router)
    app.include_router(admin.router)
    app.include_router(telegram.router)

    @app.get("/api/health")
    def health() -> dict:
        with db.read() as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            ).fetchone()[0]
        return {
            "status": "ok" if integrity == "ok" else "degraded",
            "database": integrity,
            "migration_version": version,
            "demo_mode": config.demo_mode,
        }

    @app.get("/", include_in_schema=False)
    def storefront() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/admin", include_in_schema=False)
    def admin_ui() -> FileResponse:
        return FileResponse(STATIC / "admin.html", headers={"Cache-Control": "no-cache"})

    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
