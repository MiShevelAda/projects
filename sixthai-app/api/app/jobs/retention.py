"""Delete calls past their delete_after, with every file. Also: remove the raw upload of
calls that stalled (failed or waiting for a counterpart) after RAW_FAILED_RETENTION_DAYS,
sweep upload and clip folders that have no call row, and drop old daily-limit records.
Run daily: python -m app.jobs.retention
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from .. import runner, storage
from ..config import get_settings
from ..db import session_scope
from ..models import Call, CallCreation, UploadChunk, utcnow

log = logging.getLogger("sixthai.retention")
STALLED = ("failed", "awaiting_counterpart")
RAW_GONE = ("The uploaded file was removed after {days} days without a finished analysis. "
            "Please upload it again in a new call.")
CREATIONS_KEEP_DAYS = 7


def purge_expired(now: datetime | None = None) -> int:
    """Returns how many calls were deleted."""
    at = now or utcnow()
    n = 0
    wait_s = get_settings().stop_wait_s
    with session_scope() as db:
        expired = db.execute(select(Call).where(Call.delete_after <= at)).scalars().all()
        for call in expired:
            call_id, job_id = call.id, call.job_id
            db.delete(call)
            db.commit()
            runner.stop(call_id, job_id, wait_s=wait_s)
            storage.delete_all_files(call_id)
            n += 1
    return n


def purge_stale_raw(now: datetime | None = None) -> int:
    """Raw upload, wav and caches of calls that failed or wait for a counterpart, once they
    have not changed for RAW_FAILED_RETENTION_DAYS. The call row and its clips stay; the call
    is marked failed with a message to upload again. Returns how many calls were cleared."""
    days = get_settings().raw_failed_retention_days
    cutoff = (now or utcnow()) - timedelta(days=days)
    n = 0
    with session_scope() as db:
        rows = db.execute(select(Call).where(Call.status.in_(STALLED),
                                             Call.updated_at <= cutoff)).scalars().all()
        for call in rows:
            if not storage.call_dir(call.id).exists() and call.source_ext is None:
                continue
            storage.delete_raw(call.id)
            db.execute(delete(UploadChunk).where(UploadChunk.call_id == call.id))
            call.status = "failed"
            call.step = None
            call.source_ext = None
            call.total_chunks = None
            call.upload_bytes = 0
            call.error = RAW_GONE.format(days=days)
            db.commit()
            n += 1
    return n


def sweep_orphans() -> int:
    """Upload and clip folders named like a call id with no call row left, for example
    after a worker wrote files for a call deleted meanwhile. Returns folders removed."""
    s = get_settings()
    n = 0
    with session_scope() as db:
        for root in (s.uploads_dir, s.clips_dir):
            if not root.is_dir():
                continue
            for d in root.iterdir():
                if not d.is_dir() or d.is_symlink() or not storage.is_call_id(d.name):
                    continue
                if db.get(Call, d.name) is None:
                    shutil.rmtree(d, ignore_errors=True)
                    n += 1
    return n


def prune_creations(now: datetime | None = None) -> int:
    """The daily limit needs only today's records."""
    cutoff = (now or utcnow()) - timedelta(days=CREATIONS_KEEP_DAYS)
    with session_scope() as db:
        res = db.execute(delete(CallCreation).where(CallCreation.created_at < cutoff))
        db.commit()
        return int(res.rowcount)  # type: ignore[attr-defined]


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    n = purge_expired()
    raw = purge_stale_raw()
    orphans = sweep_orphans()
    prune_creations()
    log.info("retention: deleted %d expired call(s), cleared the raw upload of %d stalled "
             "call(s), removed %d orphan folder(s)", n, raw, orphans)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
