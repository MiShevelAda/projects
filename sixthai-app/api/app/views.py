"""Response bodies for results. The evaluation-mode blinding lives here, in one place.

Before reveal (eval mode) a moment card carries only CARD_KEYS. Nothing that tells a flagged
moment from a random one leaves the server: no kind, cues, channels or confidence, no debrief
text that points at a moment, no nonverbal series, no transcript links.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Call, Debrief, Feedback, MomentRow, UtteranceRow

CARD_KEYS = ("id", "start_s", "end_s", "quote", "before", "after", "clip_url", "rating")
LOCKED_SUMMARY = "Rate every moment to see the full debrief."


def is_revealed(call: Call) -> bool:
    return (not call.eval_mode) or call.revealed


def visible_moments(db: Session, call: Call) -> list[MomentRow]:
    q = select(MomentRow).where(MomentRow.call_id == call.id)
    rows = list(db.execute(q).scalars().all())
    if not call.eval_mode:
        return sorted((r for r in rows if r.kind == "flagged"), key=lambda r: r.start_s)
    return sorted(rows, key=lambda r: r.position)


def ratings_for(db: Session, call: Call) -> dict[str, str]:
    q = select(Feedback).where(Feedback.call_id == call.id, Feedback.user_id == call.user_id)
    return {f.moment_id: f.rating for f in db.execute(q).scalars().all()}


def _said(m: MomentRow) -> str:
    return "The words were positive or agreeing."


def _showed(m: MomentRow) -> str:
    if m.cues:
        return "Observed: " + "; ".join(m.cues) + "."
    return "Observed movement in " + ", ".join(m.channels) + "."


def moment_card(m: MomentRow, rating: str | None, revealed: bool) -> dict[str, Any]:
    card: dict[str, Any] = {
        "id": m.id, "start_s": round(m.start_s, 2), "end_s": round(m.end_s, 2),
        "quote": m.quote, "before": m.before, "after": m.after,
        "clip_url": f"/api/clips/{m.id}" if m.clip_path else None, "rating": rating,
    }
    if revealed:
        card["kind"] = "flagged" if m.kind == "flagged" else "random"
        if m.kind == "flagged":
            card.update(channels=list(m.channels), confidence=m.confidence,
                        cues=list(m.cues), said=_said(m), showed=_showed(m))
    return card


def debrief_body(db: Session, call: Call) -> dict[str, Any]:
    d = db.get(Debrief, call.id)
    revealed = is_revealed(call)
    ratings = ratings_for(db, call)
    moments = [moment_card(m, ratings.get(m.id), revealed) for m in visible_moments(db, call)]
    quality = d.quality if d else {"video": "none", "notes": []}
    body: dict[str, Any] = {
        "title": call.title, "duration_s": call.duration_s, "source_type": call.source_type,
        "quality": {"video": quality.get("video", "none"), "notes": list(quality.get("notes", []))},
        "eval_mode": call.eval_mode, "revealed": revealed,
        "topics": list(d.topics) if d else [],
        "moments": moments,
    }
    app_caveats = list(d.app_caveats) if d else []
    if revealed and d is not None:
        body.update(
            summary=d.summary,
            point_to_check=({"text": d.point_text, "at_s": d.point_at_s}
                            if d.point_text else None),
            next_questions=list(d.next_questions),
            caveats=[*app_caveats, *d.engine_caveats])
    else:
        body.update(summary=LOCKED_SUMMARY, point_to_check=None, next_questions=[],
                    caveats=app_caveats)
    return body


def transcript_body(db: Session, call: Call) -> list[dict[str, Any]]:
    rows = db.execute(select(UtteranceRow).where(UtteranceRow.call_id == call.id)
                      .order_by(UtteranceRow.index)).scalars().all()
    link: dict[int, str] = {}
    if is_revealed(call):
        for m in visible_moments(db, call):
            link.setdefault(m.utt_index, m.id)
    return [{"index": r.index, "speaker": r.speaker, "start_s": round(r.start_s, 2),
             "end_s": round(r.end_s, 2), "text": r.text, "moment_id": link.get(r.index)}
            for r in rows]


def timeline_body(db: Session, call: Call) -> dict[str, Any]:
    d = db.get(Debrief, call.id)
    revealed = is_revealed(call)
    marks: list[dict[str, Any]] = []
    for m in visible_moments(db, call):
        mark: dict[str, Any] = {"id": m.id, "t": round(m.start_s, 2)}
        if revealed:
            mark["kind"] = "flagged" if m.kind == "flagged" else "random"
        marks.append(mark)
    marks.sort(key=lambda x: x["t"])
    return {"duration_s": call.duration_s,
            "text_sentiment": list(d.text_series) if d else [],
            "nonverbal": list(d.nonverbal_series) if (d and revealed) else [],
            "moments": marks}
