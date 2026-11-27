"""Job runner: RQ on Redis when REDIS_URL is set, else an in-process thread."""
from __future__ import annotations

import logging
import threading
from typing import Any

from .config import get_settings

log = logging.getLogger("sixthai.api.runner")
QUEUE = "sixthai"
_threads: dict[str, threading.Thread] = {}
_lock = threading.Lock()


def _redis() -> Any:
    from redis import Redis

    return Redis.from_url(get_settings().redis_url)


def enqueue(call_id: str) -> str:
    """Start processing. Returns a job id."""
    if get_settings().redis_url:
        from rq import Queue

        q = Queue(QUEUE, connection=_redis())
        job = q.enqueue("app.worker.process_call", call_id, job_timeout=6 * 3600,
                        result_ttl=3600, failure_ttl=7 * 86400)
        return str(job.id)
    from . import worker

    t = threading.Thread(target=worker.process_call, args=(call_id,), daemon=True,
                         name=f"call-{call_id}")
    with _lock:
        _threads[call_id] = t
    t.start()
    return f"thread-{call_id}"


def stop(call_id: str, job_id: str | None) -> None:
    """Ask a running job to stop. The worker also stops on its own at the next step once the
    call row is gone, so this is best effort."""
    if not job_id or not get_settings().redis_url or job_id.startswith("thread-"):
        return
    try:
        from rq.command import send_stop_job_command
        from rq.job import Job

        conn = _redis()
        job = Job.fetch(job_id, connection=conn)
        if job.get_status() == "started":
            send_stop_job_command(conn, job_id)
        else:
            job.cancel()
    except Exception as e:  # noqa: BLE001  a missing or finished job is fine
        log.info("stop job %s: %s", job_id, type(e).__name__)


def wait(call_id: str, timeout: float = 120.0) -> None:
    """Tests and local runs: wait for the in-process job of a call."""
    with _lock:
        t = _threads.get(call_id)
    if t is not None:
        t.join(timeout)
