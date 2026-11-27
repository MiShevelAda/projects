"""Signup with an invite code, login, logout, password change, me."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..models import InviteCode, User, utcnow
from ..schemas import LoginIn, PasswordIn, SignupIn
from ..security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    dummy_verify,
    hash_password,
    login_limiter,
    make_token,
    new_csrf,
    read_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "role": u.role}


def set_session(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, make_token(user.id, user.token_version), httponly=True,
                        samesite="lax", secure=s.cookie_secure, max_age=s.session_hours * 3600,
                        path="/")
    response.set_cookie(CSRF_COOKIE, new_csrf(), httponly=False, samesite="lax",
                        secure=s.cookie_secure, max_age=s.session_hours * 3600, path="/")


def end_sessions(db: Session, user: User) -> None:
    """Every token issued before this moment stops working."""
    db.execute(update(User).where(User.id == user.id)
               .values(token_version=User.token_version + 1))
    db.commit()
    db.refresh(user)


@router.post("/signup", status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    email = body.email.lower()
    code = body.invite_code.strip()
    # Hash first, on every path, so a taken email costs the same time as a new one.
    password_hash = hash_password(body.password)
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
        db.rollback()  # the invite is not used up
        raise HTTPException(400, "signup_failed")
    user = User(email=email, password_hash=password_hash, role="user")
    db.add(user)
    db.commit()
    set_session(response, user)
    return user_out(user)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response,
          db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    email = body.email.lower()
    ip = _client_ip(request)
    w = s.login_window_s
    # All three are counted on every attempt: per address and email, per account from any
    # address, and per address over every email.
    checks = [login_limiter.hit(f"pair|{ip}|{email}", s.login_attempts, w),
              login_limiter.hit(f"acct|{email}", s.login_account_attempts, w),
              login_limiter.hit(f"ip|{ip}", s.login_ip_attempts, w)]
    if not all(checks):
        raise HTTPException(429, "rate_limited")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        dummy_verify(body.password)
        raise HTTPException(401, "invalid_credentials")
    if not verify_password(user.password_hash, body.password):
        raise HTTPException(401, "invalid_credentials")
    set_session(response, user)
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    claims = read_token(token) if token else None
    user = db.get(User, claims[0]) if claims else None
    if user is not None and claims is not None and user.token_version == claims[1]:
        end_sessions(db, user)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.post("/password", status_code=204)
def change_password(body: PasswordIn, request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> Response:
    s = get_settings()
    if not login_limiter.hit(f"acct|{user.email}", s.login_account_attempts, s.login_window_s):
        raise HTTPException(429, "rate_limited")
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(401, "invalid_credentials")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    end_sessions(db, user)
    response = Response(status_code=204)
    set_session(response, user)  # this browser stays signed in, every other one is out
    return response


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict[str, Any]:
    return user_out(user)


@router.get("/csrf")
def csrf(request: Request) -> dict[str, str]:
    """The CSRF middleware sets the cookie on any response that lacks it; this route just
    gives a client a cheap way to get one before its first POST."""
    return {"csrf": str(getattr(request.state, "csrf", "") or request.cookies.get(CSRF_COOKIE, ""))}
