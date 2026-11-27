"""The analysis job. Phase 1 reads the words and labels speakers, then waits for the user to
pick the counterpart. Phase 2 reads voice, face and body, finds moments and writes the debrief.

Run as an RQ worker with `python -m app.worker` (needs REDIS_URL). Without Redis the API
runs `process_call` in a thread. The engine caches every step in the call's work folder, so a
rerun after a crash skips what is finished.

Privacy: nothing here logs transcript text. Only the engine's text layer talks to the model,
and it sends text and numbers only.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import media, storage
from .config import get_settings
from .db import session_scope
from .models import Call, Debrief, JobRun, MomentRow, Speaker, UtteranceRow, utcnow

log = logging.getLogger("sixthai.worker")

DEMO_CAVEAT = "Text analysis ran in demo mode. The word labels come from simple keyword rules."
ONE_SPEAKER_CAVEAT = "Only one speaker was found, so that speaker was read as the other party."
AUDIO_CAVEAT = "Audio only, so face and body were not read."
FEW_UTTS_CAVEAT = "The other party spoke only a few times, so voice readings are limited."
NEIGHBOUR_REACH = 3
Z_CAP = 8.0
_STAMP = re.compile(r"\[(\d{1,3}):(\d{2})\]")


class JobCancelled(Exception):
    """The call was deleted while the job ran."""


class UserFacingError(Exception):
    """A short message that is safe to show the user."""


def _engine() -> Any:
    from sixthai import run as engine_run

    return engine_run


def _alive(db: Session, call_id: str) -> bool:
    return db.execute(select(Call.id).where(Call.id == call_id)).first() is not None


class _Job:
    def __init__(self, db: Session, call: Call, run: JobRun) -> None:
        self.db, self.call, self.run = db, call, run
        self.t0 = utcnow()

    def step(self, step: str, progress: float) -> None:
        if not _alive(self.db, self.call.id):
            raise JobCancelled()
        if self.call.step != step:
            entry = {"step": step, "at": utcnow().isoformat(timespec="seconds"),
                     "elapsed_s": round((utcnow() - self.t0).total_seconds(), 1)}
            self.run.step_log = [*self.run.step_log, entry]
        self.call.step = step
        self.call.progress = max(self.call.progress or 0.0, min(1.0, progress))
        self._commit()

    def _commit(self) -> None:
        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            if not _alive(self.db, self.call.id):
                raise JobCancelled() from e
            raise


def process_call(call_id: str) -> None:
    """Entry point for the runner. Never raises: failures are written to the call row."""
    s = get_settings()
    db = session_scope()
    try:
        call = db.get(Call, call_id)
        if call is None or call.source_ext is None:
            return
        run = JobRun(call_id=call_id, status="running", step_log=[])
        db.add(run)
        call.status = "processing"
        call.error = None
        if call.processing_started_at is None:
            call.processing_started_at = utcnow()
        db.commit()
        job = _Job(db, call, run)
        try:
            _process(job, s.whisper_model)
            run.status = "paused" if call.status == "awaiting_counterpart" else "done"
            run.finished_at = utcnow()
            job._commit()
        except JobCancelled:
            db.rollback()
            storage.delete_all_files(call_id)
            log.info("job for call %s stopped: the call was deleted", call_id)
        except Exception as e:  # noqa: BLE001  any failure becomes a failed call
            db.rollback()
            if not _alive(db, call_id):  # deleted mid-step: the error is a symptom of that
                storage.delete_all_files(call_id)
                return
            _fail(db, call_id, run.id, e)
    finally:
        db.close()


def _fail(db: Session, call_id: str, run_id: int, e: Exception) -> None:
    db.expunge_all()
    call = db.get(Call, call_id)
    run = db.get(JobRun, run_id)
    if call is None:
        storage.delete_all_files(call_id)
        return
    step = call.step or "starting"
    # Exception messages can carry transcript words or paths, so admins see only the type
    # and the step.
    detail = f"{type(e).__name__} at {step}"
    log.error("job for call %s failed at %s: %s", call_id, step, type(e).__name__)
    call.status = "failed"
    user_msg = str(e) if isinstance(e, UserFacingError) else (
        f"Processing stopped at step {step}. Please try again or upload the file again.")
    call.error = user_msg[:300]
    if run is not None:
        run.status = "failed"
        run.error = detail[:300]
        run.finished_at = utcnow()
    db.commit()


def _process(job: _Job, model_size: str) -> None:
    call = job.call
    engine = _engine()
    assert call.source_ext is not None
    src = storage.source_path(call.id, call.source_ext)
    work = storage.work_dir(call.id)
    if not src.exists():
        raise UserFacingError("The uploaded file is missing. Please upload it again.")
    if call.counterpart is None:
        job.step("transcribing", 0.02)
        p1 = engine.run_phase1(src, work, call.language, model_size, on_step=job.step)
        _store_phase1(job.db, call, p1)
        speakers = p1["speakers"]
        if not speakers:
            raise UserFacingError("No speech was found in this recording.")
        if len(speakers) > 1:
            call.status = "awaiting_counterpart"
            call.progress = 0.4
            job._commit()
            return
        call.counterpart = speakers[0]["label"]
        call.counterpart_auto = True
        job._commit()
    try:
        p2 = engine.run_phase2(src, work, call.counterpart, call.language, model_size,
                               on_step=job.step, rating_sheet=False)
    except engine.RunError as e:
        raise UserFacingError("The chosen speaker has no lines in the transcript.") from e
    _store_phase2(job, p2)
    if call.source_type == "video":
        job.step("cutting_clips", 0.92)
        _cut_clips(job, src)
    if not _alive(job.db, call.id):
        raise JobCancelled()
    call.status = "done"
    call.step = None
    call.progress = 1.0
    call.processing_finished_at = utcnow()
    runs = job.db.execute(select(JobRun).where(JobRun.call_id == call.id)).scalars().all()
    call.processing_s = round(sum(
        ((r.finished_at or utcnow()) - r.started_at).total_seconds() for r in runs), 1)
    job._commit()
    if get_settings().delete_raw_after_processing:
        storage.delete_raw(call.id)


# ---------------------------------------------------------------- phase 1


def _store_phase1(db: Session, call: Call, p1: dict[str, Any]) -> None:
    db.execute(delete(Speaker).where(Speaker.call_id == call.id))
    db.execute(delete(UtteranceRow).where(UtteranceRow.call_id == call.id))
    for sp in p1["speakers"]:
        db.add(Speaker(call_id=call.id, label=sp["label"], sample_quotes=sp["sample_quotes"],
                       utterance_count=sp["utterance_count"]))
    for u in p1["utterances"]:
        db.add(UtteranceRow(call_id=call.id, index=u.index, speaker=u.speaker,
                            start_s=round(u.start, 3), end_s=round(u.end, 3), text=u.text))
    if not call.duration_s:
        call.duration_s = round(float(p1["duration"]), 2)


# ---------------------------------------------------------------- phase 2


def neighbours(utts: list[Any], utt_index: int, quote: str,
               others: set[int]) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    """Nearest line before and after a moment, skipping other moments' lines when possible."""
    by_index = {u.index: u for u in utts}

    def pick(step: int) -> dict[str, str] | None:
        fallback = None
        for k in range(1, NEIGHBOUR_REACH + 1):
            u = by_index.get(utt_index + step * k)
            if u is None or u.text.strip() == quote.strip():
                continue
            if u.index in others:
                fallback = fallback or u
                continue
            return {"speaker": u.speaker, "text": u.text}
        return {"speaker": fallback.speaker, "text": fallback.text} if fallback else None

    return pick(-1), pick(1)


def topics_from(sentiments: dict[int, dict[str, Any]]) -> list[dict[str, str]]:
    groups: dict[str, list[float]] = defaultdict(list)
    for v in sentiments.values():
        groups[str(v["topic"])].append(float(v["text_sentiment"]))
    ranked = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:8]
    out = []
    for topic, vals in ranked:
        mean = sum(vals) / len(vals)
        label = "Positive" if mean >= 0.3 else "Negative" if mean <= -0.3 else "Mixed"
        out.append({"topic": topic, "label": label})
    return out


def nonverbal_series(cp_utts: list[Any], events: list[Any]) -> list[dict[str, float]]:
    out = []
    for u in cp_utts:
        w0, w1 = max(0.0, u.start - 1.0), u.end + 2.0
        v = sum(e.weight * min(abs(e.peak_z), Z_CAP) / Z_CAP for e in events
                if e.speaker == u.speaker and e.negative_leaning and e.start < w1
                and e.end > w0)
        out.append({"t": round((u.start + u.end) / 2, 2), "v": round(min(1.0, v), 3)})
    return out


def quality_from(call: Call, p2: dict[str, Any]) -> dict[str, Any]:
    if call.source_type != "video":
        return {"video": "none", "notes": ["No video in this file."]}
    info = call.media_info or {}
    notes: list[str] = []
    if float(info.get("fps") or 0) and float(info.get("fps") or 0) < 20:
        notes.append("The frame rate is below 20 per second, so short face movements "
                     "can be missed.")
    if int(info.get("height") or 0) and int(info.get("height") or 0) < 360:
        notes.append("The video is small, so face detail is limited.")
    if not p2.get("faces"):
        notes.append("No face was found in the video.")
    moments = p2["moments"]
    seen_poorly = [m for m in moments if any(
        q.startswith(("face_visible", "face_small", "no_face_found")) for q in m.quality_flags)]
    if moments and len(seen_poorly) * 2 > len(moments):
        notes.append("The face was small or out of view for part of the call.")
    return {"video": "limited" if notes else "good", "notes": notes}


def _plain_stamps(text: str, keep: bool) -> str:
    """The engine cites times as [mm:ss]. Show them as (m:ss), or drop them when there is
    nothing to point at (a call with no flagged moment still got a [00:00] in the summary)."""
    if not keep:
        return re.sub(r"\s*\[\d{1,3}:\d{2}\]", "", text)
    return _STAMP.sub(lambda m: f"({int(m.group(1))}:{m.group(2)})", text)


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _point(text: str | None, has_flagged: bool) -> tuple[str | None, float | None]:
    if not text or not has_flagged:
        return None, None
    m = _STAMP.search(text)
    at = float(int(m.group(1)) * 60 + int(m.group(2))) if m else None
    return text, at


def balance(moments: list[Any]) -> list[Any]:
    """Evaluation mode shows flagged and random cards in equal numbers, so the count of
    cards tells nothing. When the engine found fewer matched random moments than flagged
    ones, the flagged list is cut to the same number, keeping the highest scored; extra
    random moments are cut the same way, in engine order."""
    flagged = [m for m in moments if m.kind == "flagged"]
    controls = [m for m in moments if m.kind != "flagged"]
    n = min(len(flagged), len(controls))
    keep = sorted(flagged, key=lambda m: -float(m.score))[:n] + controls[:n]
    kept = {id(m) for m in keep}
    return [m for m in moments if id(m) in kept]


def _store_phase2(job: _Job, p2: dict[str, Any]) -> None:
    db, call = job.db, job.call
    if not _alive(db, call.id):
        raise JobCancelled()
    utts = p2["utterances"]
    sentiments: dict[int, dict[str, Any]] = p2["sentiments"]
    found = balance(list(p2["moments"])) if call.eval_mode else list(p2["moments"])
    moments = sorted(found, key=lambda m: (m.start, m.end, m.utt_index))
    order = list(range(len(moments)))
    secrets.SystemRandom().shuffle(order)  # per call, never by kind
    db.execute(delete(MomentRow).where(MomentRow.call_id == call.id))
    for pos, i in enumerate(order):
        m = moments[i]
        others = {o.utt_index for o in moments if o is not m}
        before, after = neighbours(utts, m.utt_index, m.quote, others)
        db.add(MomentRow(call_id=call.id, position=pos, kind=m.kind, utt_index=m.utt_index,
                         start_s=round(m.start, 3), end_s=round(m.end, 3), quote=m.quote,
                         before=before, after=after, channels=list(m.channels),
                         confidence=m.confidence, cues=_unique(list(m.cues)), score=float(m.score),
                         quality_flags=list(m.quality_flags)))
    rows = db.execute(select(UtteranceRow).where(UtteranceRow.call_id == call.id)).scalars()
    for row in rows:
        sv = sentiments.get(row.index)
        row.sentiment = float(sv["text_sentiment"]) if sv else None
    d = p2["debrief"]
    has_flagged = any(m.kind == "flagged" for m in moments)
    point_text, point_at = _point(d.get("point_to_check"), has_flagged)
    app_caveats: list[str] = []
    demo = not os.environ.get("ANTHROPIC_API_KEY")
    if demo:
        app_caveats.append(DEMO_CAVEAT)
    if call.counterpart_auto:
        app_caveats.append(ONE_SPEAKER_CAVEAT)
    if call.source_type != "video":
        app_caveats.append(AUDIO_CAVEAT)
    cp_utts = p2["counterpart_utterances"]
    if len(cp_utts) < 10:
        app_caveats.append(FEW_UTTS_CAVEAT)
    db.execute(delete(Debrief).where(Debrief.call_id == call.id))
    db.add(Debrief(
        call_id=call.id, summary=_plain_stamps(d.get("summary", ""), has_flagged),
        point_text=_plain_stamps(point_text, has_flagged) if point_text else None,
        point_at_s=point_at,
        next_questions=[_plain_stamps(q, has_flagged) for q in d.get("next_questions", [])],
        engine_caveats=list(d.get("caveats", [])), app_caveats=app_caveats,
        topics=topics_from(sentiments), quality=quality_from(call, p2),
        text_series=[{"t": round((u.start + u.end) / 2, 2),
                      "v": round(float(sentiments[u.index]["text_sentiment"]), 3)}
                     for u in cp_utts if u.index in sentiments],
        nonverbal_series=nonverbal_series(cp_utts, p2["events"]), demo_mode=demo))
    if not call.duration_s:
        call.duration_s = round(float(p2["duration"]), 2)
    if not moments:
        call.revealed = True  # nothing to rate, so nothing to hide
    job._commit()


def _cut_clips(job: _Job, src: Path) -> None:
    rows = job.db.execute(select(MomentRow).where(MomentRow.call_id == job.call.id)
                          .order_by(MomentRow.position)).scalars().all()
    for row in rows:
        if not _alive(job.db, job.call.id):
            raise JobCancelled()
        dst = storage.clip_path(job.call.id, row.id)
        if dst.exists() or media.cut_clip(src, dst, row.start_s, job.call.duration_s):
            row.clip_path = dst.name
    job._commit()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    s = get_settings()
    if not s.redis_url:
        print("REDIS_URL is empty: the API runs jobs in its own process. Nothing to do.",
              file=sys.stderr)
        return 2
    from redis import Redis
    from rq import Queue, Worker

    from .runner import QUEUE

    conn = Redis.from_url(s.redis_url)
    Worker([Queue(QUEUE, connection=conn)], connection=conn).work(with_scheduler=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
