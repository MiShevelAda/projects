"""Request dependencies: the current user, admin role and call ownership."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .db import get_db
from .models import Call, MomentRow, User
from .security import SESSION_COOKIE, read_token


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    claims = read_token(token) if token else None
    user = db.get(User, claims[0]) if claims else None
    if user is None or claims is None or user.token_version != claims[1]:
        raise HTTPException(401, "not_authenticated")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "forbidden")
    return user


def own_call(db: Session, user: User, call_id: str) -> Call:
    """Another user's call is always 404, never 403. Admins get no exception."""
    call = db.get(Call, call_id) if len(call_id) <= 64 else None
    if call is None or call.user_id != user.id:
        raise HTTPException(404, "not_found")
    return call


def own_moment(db: Session, user: User, moment_id: str) -> tuple[MomentRow, Call]:
    m = db.get(MomentRow, moment_id) if len(moment_id) <= 64 else None
    if m is None:
        raise HTTPException(404, "not_found")
    call = own_call(db, user, m.call_id)
    if call.status != "done":
        raise HTTPException(404, "not_found")
    if not call.eval_mode and m.kind != "flagged":
        raise HTTPException(404, "not_found")
    return m, call
