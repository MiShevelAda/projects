"""Admin: invites, aggregate stats, failed jobs, feedback export. No transcripts, quotes or
clips of other users are reachable from here."""
from __future__ import annotations

import csv
import io
import secrets
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import admin_user
from ..models import Call, Feedback, InviteCode, JobRun, MomentRow, User, utcnow
from ..schemas import InviteIn

router = APIRouter(prefix="/api/admin", tags=["admin"])
PASS_FLAGGED, PASS_CONTROL = 0.60, 0.30
MIN_CALLS, MIN_RATED_PER_ARM = 10, 30


@router.post("/invites")
def create_invite(body: InviteIn, admin: User = Depends(admin_user),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    code = secrets.token_urlsafe(9)
    db.add(InviteCode(code=code, max_uses=body.max_uses, uses=0, created_by=admin.id,
                      expires_at=utcnow() + timedelta(days=body.expires_days)))
    db.commit()
    return {"code": code}


@router.get("/invites")
def list_invites(admin: User = Depends(admin_user),
                 db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(select(InviteCode).order_by(InviteCode.created_at.desc())).scalars()
    return [{"code": r.code, "max_uses": r.max_uses, "uses": r.uses,
             "expires_at": r.expires_at.isoformat() + "Z",
             "created_at": r.created_at.isoformat() + "Z",
             "active": r.uses < r.max_uses and r.expires_at > utcnow()} for r in rows]


def _rate(yes: int, n: int) -> float | None:
    return round(yes / n, 4) if n else None


def feedback_stats(db: Session) -> dict[str, Any]:
    rows = db.execute(select(Feedback.rating, Feedback.call_id, MomentRow.kind,
                             MomentRow.confidence, MomentRow.channels)
                      .join(MomentRow, MomentRow.id == Feedback.moment_id)
                      .where(Feedback.blind.is_(True))).all()
    arms: dict[str, dict[str, int]] = {k: {"yes": 0, "no": 0, "unsure": 0}
                                       for k in ("flagged", "control")}
    by_conf = {k: [0, 0] for k in ("high", "medium", "low")}
    by_chan = {k: [0, 0] for k in ("face", "voice", "body")}
    calls: set[str] = set()
    for rating, call_id, kind, conf, channels in rows:
        calls.add(call_id)
        arm = "flagged" if kind == "flagged" else "control"
        arms[arm][rating] += 1
        if arm == "flagged":
            yes = 1 if rating == "yes" else 0
            if conf in by_conf:
                by_conf[conf][0] += yes
                by_conf[conf][1] += 1
            for ch in channels or []:
                if ch in by_chan:
                    by_chan[ch][0] += yes
                    by_chan[ch][1] += 1
    fl, co = arms["flagged"], arms["control"]
    n_fl, n_co = sum(fl.values()), sum(co.values())
    rf, rc = _rate(fl["yes"], n_fl), _rate(co["yes"], n_co)
    rf_ex = _rate(fl["yes"], fl["yes"] + fl["no"])
    rc_ex = _rate(co["yes"], co["yes"] + co["no"])

    def bar(f: float | None, c: float | None) -> bool:
        return f is not None and c is not None and f >= PASS_FLAGGED and c <= PASS_CONTROL

    assessable = len(calls) >= MIN_CALLS and min(n_fl, n_co) >= MIN_RATED_PER_ARM
    return {
        "rated": len(rows),
        "useful_rate_flagged": rf, "useful_rate_random": rc,
        "by_confidence": {k: _rate(*v) for k, v in by_conf.items()},
        "by_channel": {k: _rate(*v) for k, v in by_chan.items()},
        "n_flagged": n_fl, "n_random": n_co,
        "bar_met": (bar(rf, rc) and bar(rf_ex, rc_ex)) if assessable else None,
    }


@router.get("/stats")
def stats(admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    users = db.execute(select(func.count()).select_from(User)).scalar_one()
    calls = db.execute(select(func.count()).select_from(Call)).scalar_one()
    failed = db.execute(select(func.count()).select_from(Call)
                        .where(Call.status == "failed")).scalar_one()
    done = db.execute(select(Call.processing_s, Call.duration_s).where(
        Call.status == "done", Call.processing_s.is_not(None),
        Call.duration_s.is_not(None))).all()
    per_min = [p / (d / 60.0) for p, d in done if p is not None and d and d > 0]
    return {"users": users, "calls": calls, "failed_calls": failed,
            "avg_processing_s_per_media_minute": (round(sum(per_min) / len(per_min), 1)
                                                  if per_min else None),
            "feedback": feedback_stats(db)}


@router.get("/failed")
def failed(admin: User = Depends(admin_user),
           db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.execute(select(JobRun, Call.step, Call.created_at)
                      .join(Call, Call.id == JobRun.call_id)
                      .where(JobRun.status == "failed")
                      .order_by(JobRun.started_at.desc()).limit(200)).all()
    return [{"call_id": r.call_id, "step": step, "error": r.error,
             "created_at": r.started_at.isoformat() + "Z", "job_id": r.id,
             "call_created_at": created.isoformat() + "Z", "step_log": list(r.step_log)}
            for r, step, created in rows]


@router.get("/feedback.csv")
def feedback_csv(admin: User = Depends(admin_user), db: Session = Depends(get_db)) -> Response:
    rows = db.execute(select(Feedback, MomentRow.kind, MomentRow.confidence, MomentRow.channels)
                      .join(MomentRow, MomentRow.id == Feedback.moment_id)
                      .order_by(Feedback.created_at)).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["moment_id", "call_id", "kind", "confidence", "channels", "rating",
                "has_comment", "rated_at"])
    for f, kind, conf, channels in rows:
        w.writerow([f.moment_id, f.call_id, "flagged" if kind == "flagged" else "random",
                    conf if kind == "flagged" else "", "|".join(channels or [])
                    if kind == "flagged" else "", f.rating, "yes" if f.comment else "no",
                    f.updated_at.isoformat() + "Z"])
    return Response(buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="feedback.csv"'})
