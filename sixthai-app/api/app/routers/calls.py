"""Calls: create with consent, chunked upload, process, status, counterpart, delete."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import media, runner, storage
from ..config import get_settings
from ..db import get_db
from ..deps import current_user, own_call
from ..models import Call, MomentRow, Speaker, UploadChunk, User, utcnow
from ..schemas import CallIn, CounterpartIn

log = logging.getLogger("sixthai.api.calls")
router = APIRouter(prefix="/api/calls", tags=["calls"])
RUNNING = ("queued", "processing")
SPEAKER_STATES = ("awaiting_counterpart", "done")


def consent_ok(call: Call) -> bool:
    return bool(call.consent_informed and call.consent_external_party and call.consent_terms
                and call.consent_at is not None)


def retention_for(user: User) -> int:
    return user.retention_days or get_settings().retention_days


@router.post("", status_code=201)
def create_call(body: CallIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    c = body.consent
    if c is None or not (c.informed and c.external_party and c.terms):
        raise HTTPException(422, "consent_required")
    s = get_settings()
    now = utcnow()
    day0 = datetime(now.year, now.month, now.day)
    today = db.execute(select(func.count()).select_from(Call).where(
        Call.user_id == user.id, Call.created_at >= day0)).scalar_one()
    if today >= s.daily_call_limit:
        raise HTTPException(429, "daily_limit")
    call = Call(user_id=user.id, title=body.title.strip() or "Untitled call",
                language=body.language, consent_informed=True, consent_external_party=True,
                consent_terms=True, consent_at=now, status="created", eval_mode=s.eval_mode,
                created_at=now, delete_after=now + timedelta(days=retention_for(user)),
                step_log=[], media_info={})
    db.add(call)
    db.commit()
    return {"id": call.id, "status": call.status}


@router.put("/{call_id}/chunks/{n}")
async def put_chunk(call_id: str, n: int, request: Request,
                    x_total_chunks: int = Header(...), x_filename: str = Header(...),
                    user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    s = get_settings()
    call = own_call(db, user, call_id)
    if call.status not in ("created", "uploading"):
        raise HTTPException(409, "upload_closed")
    ext = storage.ext_from_filename(x_filename)
    if ext is None:
        raise HTTPException(415, "unsupported_media")
    if x_total_chunks < 1 or x_total_chunks > 100000 or not 0 <= n < x_total_chunks:
        raise HTTPException(422, "bad_chunk_index")
    if call.total_chunks is not None and call.total_chunks != x_total_chunks:
        raise HTTPException(422, "total_chunks_changed")
    if call.source_ext is not None:  # already assembled: a repeat is a no-op
        return {"n": n, "received": call.total_chunks, "total": call.total_chunks,
                "complete": True}
    max_chunk = s.max_chunk_mb * 1024 * 1024
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > max_chunk:
            raise HTTPException(413, "chunk_too_large")
    if not data:
        raise HTTPException(422, "empty_chunk")
    old = db.get(UploadChunk, (call.id, n))
    others = db.execute(select(func.coalesce(func.sum(UploadChunk.size), 0)).where(
        UploadChunk.call_id == call.id, UploadChunk.n != n)).scalar_one()
    if int(others) + len(data) > s.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "upload_too_large")
    path = storage.chunk_path(call.id, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(bytes(data))
    tmp.replace(path)
    if old is None:
        db.add(UploadChunk(call_id=call.id, n=n, size=len(data)))
    else:
        old.size = len(data)
        old.received_at = utcnow()
    call.total_chunks = x_total_chunks
    call.status = "uploading"
    call.upload_bytes = int(others) + len(data)
    db.commit()
    received = db.execute(select(func.count()).select_from(UploadChunk)
                          .where(UploadChunk.call_id == call.id)).scalar_one()
    complete = received == x_total_chunks
    if complete:
        _assemble(db, call, ext)
    return {"n": n, "received": received, "total": x_total_chunks, "complete": complete}


def _assemble(db: Session, call: Call, ext: str) -> None:
    """Join the chunks into source.<ext>, then check the bytes with ffprobe."""
    assert call.total_chunks is not None
    dst = storage.source_path(call.id, ext)
    tmp = dst.with_name("assembling.tmp")
    with open(tmp, "wb") as out:
        for i in range(call.total_chunks):
            with open(storage.chunk_path(call.id, i), "rb") as part:
                while block := part.read(1 << 20):
                    out.write(block)
    try:
        info = media.probe(tmp, ext)
    except media.MediaError as e:
        tmp.unlink(missing_ok=True)
        storage.delete_raw(call.id)
        db.execute(delete(UploadChunk).where(UploadChunk.call_id == call.id))
        call.status = "created"
        call.total_chunks = None
        call.upload_bytes = 0
        db.commit()
        raise HTTPException(415, str(e)) from e
    tmp.replace(dst)
    for i in range(call.total_chunks):
        storage.chunk_path(call.id, i).unlink(missing_ok=True)
    call.source_ext = ext
    call.source_type = info.source_type
    call.duration_s = round(info.duration_s, 2)
    call.media_info = info.as_dict()
    db.commit()


def _running_jobs(db: Session, user: User) -> int:
    return int(db.execute(select(func.count()).select_from(Call).where(
        Call.user_id == user.id, Call.status.in_(RUNNING))).scalar_one())


def _start(db: Session, call: Call) -> None:
    call.status = "queued"
    db.commit()
    try:
        call.job_id = runner.enqueue(call.id)
    except Exception as e:
        call.status = "failed"
        call.error = "The job queue is not reachable. Please try again later."
        db.commit()
        raise HTTPException(503, "queue_unavailable") from e
    db.commit()


@router.post("/{call_id}/process", status_code=202)
def process(call_id: str, user: User = Depends(current_user),
            db: Session = Depends(get_db)) -> dict[str, Any]:
    call = own_call(db, user, call_id)
    if not consent_ok(call):
        raise HTTPException(422, "consent_required")
    if call.status not in ("created", "uploading", "failed"):
        raise HTTPException(409, "already_processing")
    if call.source_ext is None or not storage.source_path(call.id, call.source_ext).exists():
        raise HTTPException(409, "upload_incomplete")
    if _running_jobs(db, user) >= get_settings().max_running_jobs:
        raise HTTPException(429, "too_many_jobs")
    call.progress = 0.0
    _start(db, call)
    return {"id": call.id, "status": call.status}


def _moment_count(db: Session, call: Call) -> int:
    q = select(func.count()).select_from(MomentRow).where(MomentRow.call_id == call.id)
    if not call.eval_mode:
        q = q.where(MomentRow.kind == "flagged")
    return int(db.execute(q).scalar_one())


@router.get("")
def list_calls(user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    calls = db.execute(select(Call).where(Call.user_id == user.id)
                       .order_by(Call.created_at.desc())).scalars().all()
    return [{"id": c.id, "title": c.title, "created_at": c.created_at.isoformat() + "Z",
             "duration_s": c.duration_s, "status": c.status, "source_type": c.source_type,
             "moment_count": _moment_count(db, c) if c.status == "done" else 0}
            for c in calls]


def _eta(call: Call) -> float | None:
    if call.status != "processing" or not call.processing_started_at:
        return None
    p = call.progress or 0.0
    if p < 0.05 or p >= 1:
        return None
    elapsed = (utcnow() - call.processing_started_at).total_seconds()
    return round(elapsed * (1 - p) / p, 0)


@router.get("/{call_id}")
def get_call(call_id: str, user: User = Depends(current_user),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    call = own_call(db, user, call_id)
    speakers: list[dict[str, Any]] = []
    if call.status in SPEAKER_STATES or (call.status in RUNNING and call.counterpart):
        rows = db.execute(select(Speaker).where(Speaker.call_id == call.id)
                          .order_by(Speaker.label)).scalars().all()
        speakers = [{"label": r.label, "sample_quotes": list(r.sample_quotes),
                     "utterance_count": r.utterance_count} for r in rows]
    return {"id": call.id, "title": call.title, "status": call.status, "step": call.step,
            "progress": round(float(call.progress or 0.0), 3), "eta_s": _eta(call),
            "error": call.error, "source_type": call.source_type,
            "duration_s": call.duration_s, "language": call.language, "speakers": speakers,
            "counterpart": call.counterpart}


@router.post("/{call_id}/counterpart", status_code=202)
def pick_counterpart(call_id: str, body: CounterpartIn, user: User = Depends(current_user),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    call = own_call(db, user, call_id)
    if call.status != "awaiting_counterpart":
        raise HTTPException(409, "not_awaiting_counterpart")
    if not consent_ok(call):
        raise HTTPException(422, "consent_required")
    labels = set(db.execute(select(Speaker.label).where(Speaker.call_id == call.id))
                 .scalars().all())
    if body.speaker not in labels:
        raise HTTPException(422, "unknown_speaker")
    call.counterpart = body.speaker
    call.counterpart_auto = False
    _start(db, call)
    return {"id": call.id, "status": call.status}


def delete_call(db: Session, call: Call) -> None:
    """Rows and files, at once. A running job notices the missing row and stops."""
    call_id, job_id = call.id, call.job_id
    db.delete(call)
    db.commit()
    runner.stop(call_id, job_id)
    storage.delete_all_files(call_id)


@router.delete("/{call_id}", status_code=204)
def delete_one(call_id: str, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> Response:
    call = own_call(db, user, call_id)
    delete_call(db, call)
    return Response(status_code=204)
