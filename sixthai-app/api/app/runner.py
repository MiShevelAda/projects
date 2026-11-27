"""Job runner: RQ on Redis when REDIS_URL is set, else an in-process thread."""
from __future__ import annotations

import logging
import threading
import time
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


def stop(call_id: str, job_id: str | None, wait_s: float = 0.0) -> bool:
    """Ask a running job to stop and wait up to wait_s until it has. True when the job is
    known to be stopped (or there was none). The worker also stops on its own at the next
    step once the call row is gone."""
    if get_settings().redis_url and job_id and not job_id.startswith("thread-"):
        return _stop_rq(job_id, wait_s)
    with _lock:
        t = _threads.get(call_id)
    if t is None or t is threading.current_thread():
        return True
    t.join(wait_s)
    return not t.is_alive()


_RQ_DONE = ("finished", "failed", "stopped", "canceled")


def _stop_rq(job_id: str, wait_s: float) -> bool:
    try:
        from rq.command import send_stop_job_command
        from rq.job import Job

        conn = _redis()
        job = Job.fetch(job_id, connection=conn)
        if job.get_status() == "started":
            send_stop_job_command(conn, job_id)
        else:
            job.cancel()
        deadline = time.monotonic() + wait_s
        while True:
            status = job.get_status(refresh=True)
            if status is None or str(getattr(status, "value", status)) in _RQ_DONE:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)
    except Exception as e:  # noqa: BLE001  a missing or finished job is fine
        log.info("stop job %s: %s", job_id, type(e).__name__)
        return True


def wait(call_id: str, timeout: float = 120.0) -> None:
    """Tests and local runs: wait for the in-process job of a call."""
    with _lock:
        t = _threads.get(call_id)
    if t is not None:
        t.join(timeout)
