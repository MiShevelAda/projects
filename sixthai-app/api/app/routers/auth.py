"""Signup with an invite code, login, logout, me."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..models import InviteCode, User, utcnow
from ..schemas import LoginIn, SignupIn
from ..security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    hash_password,
    login_limiter,
    make_token,
    new_csrf,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "role": u.role}


def set_session(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, make_token(user.id), httponly=True, samesite="lax",
                        secure=s.cookie_secure, max_age=s.session_hours * 3600, path="/")
    response.set_cookie(CSRF_COOKIE, new_csrf(), httponly=False, samesite="lax",
                        secure=s.cookie_secure, max_age=s.session_hours * 3600, path="/")


@router.post("/signup", status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    email = body.email.lower()
    code = body.invite_code.strip()
    res = db.execute(
        update(InviteCode)
        .where(InviteCode.code == code, InviteCode.uses < InviteCode.max_uses,
               InviteCode.expires_at > utcnow())
        .values(uses=InviteCode.uses + 1))
    if res.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        raise HTTPException(400, "invite_invalid")
    exists = db.execute(select(func.count()).select_from(User)
                        .where(User.email == email)).scalar_one()
    if exists:
        db.rollback()
        raise HTTPException(409, "email_taken")
    user = User(email=email, password_hash=hash_password(body.password), role="user")
    db.add(user)
    db.commit()
    set_session(response, user)
    return user_out(user)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response,
          db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    email = body.email.lower()
    ip = request.client.host if request.client else "unknown"
    if not login_limiter.hit(f"{ip}|{email}", s.login_attempts, s.login_window_s):
        raise HTTPException(429, "rate_limited")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None or not verify_password(user.password_hash, body.password):
        raise HTTPException(401, "invalid_credentials")
    set_session(response, user)
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> Response:
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict[str, Any]:
    return user_out(user)


@router.get("/csrf")
def csrf(request: Request) -> dict[str, str]:
    """The CSRF middleware sets the cookie on any response that lacks it; this route just
    gives a client a cheap way to get one before its first POST."""
    return {"csrf": str(getattr(request.state, "csrf", "") or request.cookies.get(CSRF_COOKIE, ""))}
