"""FastAPI app: routes, CSRF check, startup (migrations and the first admin)."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from .config import get_settings
from .db import Base, get_engine, session_scope
from .models import User
from .routers import account, admin, auth, calls, results
from .security import CSRF_COOKIE, CSRF_HEADER, check_secrets, csrf_ok, hash_password, new_csrf

log = logging.getLogger("sixthai.api")
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def migrate() -> None:
    """Alembic upgrade to head. Falls back to create_all when alembic files are missing."""
    from pathlib import Path

    ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    if not ini.exists():
        Base.metadata.create_all(get_engine())
        return
    from alembic.config import Config

    from alembic import command

    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().db_url)
    command.upgrade(cfg, "head")


def bootstrap_admin() -> None:
    s = get_settings()
    if not s.admin_email or not s.admin_password:
        return
    email = s.admin_email.lower()
    with session_scope() as db:
        if db.execute(select(User).where(User.email == email)).scalar_one_or_none() is None:
            db.add(User(email=email, password_hash=hash_password(s.admin_password),
                        role="admin"))
            db.commit()
            log.info("created the first admin account from ADMIN_EMAIL")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    check_secrets()  # raises before anything else when COOKIE_SECURE=true and a secret is weak
    s = get_settings()
    s.uploads_dir.mkdir(parents=True, exist_ok=True)
    s.clips_dir.mkdir(parents=True, exist_ok=True)
    if s.migrate_on_start:
        migrate()
    bootstrap_admin()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="SixthAI beta API", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.middleware("http")
    async def csrf_guard(request: Request,
                         call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        cookie = request.cookies.get(CSRF_COOKIE)
        request.state.csrf = cookie or new_csrf()
        if request.method in UNSAFE and not csrf_ok(cookie, request.headers.get(CSRF_HEADER)):
            response: Response = JSONResponse({"detail": "csrf_failed"}, status_code=403)
        else:
            response = await call_next(request)
        sets_csrf = any(k == b"set-cookie" and v.startswith(CSRF_COOKIE.encode() + b"=")
                        for k, v in response.raw_headers)
        if not cookie and not sets_csrf:
            s = get_settings()
            response.set_cookie(CSRF_COOKIE, request.state.csrf, httponly=False,
                                samesite="lax", secure=s.cookie_secure, path="/",
                                max_age=s.session_hours * 3600)
        return response

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    for r in (auth.router, calls.router, results.router, account.router, admin.router):
        app.include_router(r)
    return app


app = create_app()
