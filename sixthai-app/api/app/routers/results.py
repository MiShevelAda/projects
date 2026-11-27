"""Debrief, transcript, timeline, export, clips and feedback."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import storage, views
from ..db import get_db
from ..deps import current_user, own_call, own_moment
from ..models import Call, CallFeedback, Feedback, MomentRow, User
from ..schemas import CallFeedbackIn, FeedbackIn

router = APIRouter(prefix="/api", tags=["results"])


def done_call(db: Session, user: User, call_id: str) -> Call:
    call = own_call(db, user, call_id)
    if call.status != "done":
        raise HTTPException(409, "not_done")
    return call


@router.get("/calls/{call_id}/debrief")
def debrief(call_id: str, user: User = Depends(current_user),
            db: Session = Depends(get_db)) -> dict[str, Any]:
    return views.debrief_body(db, done_call(db, user, call_id))


@router.get("/calls/{call_id}/export.json")
def export(call_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db)) -> Response:
    call = done_call(db, user, call_id)
    body = json.dumps(views.debrief_body(db, call), ensure_ascii=False, indent=2)
    return Response(body, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="sixthai-{call.id[:8]}.json"'})


@router.get("/calls/{call_id}/transcript")
def transcript(call_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return views.transcript_body(db, done_call(db, user, call_id))


@router.get("/calls/{call_id}/timeline")
def timeline(call_id: str, user: User = Depends(current_user),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    return views.timeline_body(db, done_call(db, user, call_id))


@router.get("/clips/{moment_id}")
def clip(moment_id: str, user: User = Depends(current_user),
         db: Session = Depends(get_db)) -> FileResponse:
    m, call = own_moment(db, user, moment_id)
    if not m.clip_path:
        raise HTTPException(404, "not_found")
    path = storage.clip_path(call.id, m.id)
    if not path.is_file():
        raise HTTPException(404, "not_found")
    # FileResponse answers Range requests with 206 and Content-Range.
    return FileResponse(path, media_type="video/mp4",
                        headers={"Cache-Control": "private, max-age=3600"})


def _maybe_reveal(db: Session, call: Call) -> None:
    if not call.eval_mode or call.revealed:
        return
    total = db.execute(select(func.count()).select_from(MomentRow)
                       .where(MomentRow.call_id == call.id)).scalar_one()
    rated = db.execute(select(func.count()).select_from(Feedback).where(
        Feedback.call_id == call.id, Feedback.user_id == call.user_id)).scalar_one()
    if rated >= total:
        call.revealed = True


@router.post("/feedback")
def feedback(body: FeedbackIn, user: User = Depends(current_user),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    m, call = own_moment(db, user, body.moment_id)
    if call.eval_mode and call.revealed:
        # Once kind and cues are visible a new rating is no longer blind.
        raise HTTPException(409, "already_revealed")
    blind = not views.is_revealed(call)
    row = db.execute(select(Feedback).where(Feedback.user_id == user.id,
                                            Feedback.moment_id == m.id)).scalar_one_or_none()
    if row is None:
        db.add(Feedback(user_id=user.id, call_id=call.id, moment_id=m.id, rating=body.rating,
                        comment=body.comment, blind=blind))
    else:
        row.rating = body.rating
        row.comment = body.comment
        row.blind = blind
    db.flush()
    _maybe_reveal(db, call)
    db.commit()
    return {"moment_id": m.id, "rating": body.rating, "revealed": views.is_revealed(call)}


@router.post("/feedback/call")
def call_feedback(body: CallFeedbackIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    call = done_call(db, user, body.call_id)
    row = db.execute(select(CallFeedback).where(
        CallFeedback.user_id == user.id, CallFeedback.call_id == call.id)).scalar_one_or_none()
    if row is None:
        db.add(CallFeedback(user_id=user.id, call_id=call.id, useful=body.useful,
                            comment=body.comment))
    else:
        row.useful = body.useful
        row.comment = body.comment
    db.commit()
    return {"call_id": call.id, "useful": body.useful}
