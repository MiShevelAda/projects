"""Settings and delete-all."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import Call, User
from ..schemas import SettingsIn
from .calls import delete_call, retention_for

router = APIRouter(prefix="/api/me", tags=["account"])


@router.get("/settings")
def get_settings_route(user: User = Depends(current_user)) -> dict[str, Any]:
    return {"retention_days": retention_for(user), "language": user.language}


@router.put("/settings")
def put_settings(body: SettingsIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    user.retention_days = body.retention_days
    user.language = body.language
    for call in db.execute(select(Call).where(Call.user_id == user.id)).scalars():
        call.delete_after = call.created_at + timedelta(days=body.retention_days)
    db.commit()
    return {"retention_days": body.retention_days, "language": body.language}


@router.delete("/data", status_code=204)
def delete_data(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    for call in db.execute(select(Call).where(Call.user_id == user.id)).scalars().all():
        delete_call(db, call)
    return Response(status_code=204)
