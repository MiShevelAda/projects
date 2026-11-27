"""Delete calls past their delete_after, with every file. Run daily:
python -m app.jobs.retention
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select

from .. import runner, storage
from ..db import session_scope
from ..models import Call, utcnow

log = logging.getLogger("sixthai.retention")


def purge_expired(now: datetime | None = None) -> int:
    """Returns how many calls were deleted."""
    at = now or utcnow()
    n = 0
    with session_scope() as db:
        expired = db.execute(select(Call).where(Call.delete_after <= at)).scalars().all()
        for call in expired:
            call_id, job_id = call.id, call.job_id
            db.delete(call)
            db.commit()
            runner.stop(call_id, job_id)
            storage.delete_all_files(call_id)
            n += 1
    return n


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    n = purge_expired()
    log.info("retention: deleted %d expired call(s)", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
