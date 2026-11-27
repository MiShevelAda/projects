"""The Redis path: jobs go through RQ and a worker picks them up. Uses a throwaway local
redis-server; skipped when it is not installed."""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import create_call, csrf, make_audio, upload

pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None,
                                reason="redis-server not installed")


@pytest.fixture
def redis_url(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["redis-server", "--port", str(port), "--save", "",
                             "--appendonly", "no", "--dir", str(tmp_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"redis://127.0.0.1:{port}/0"
    from redis import Redis
    for _ in range(50):
        try:
            Redis.from_url(url).ping()
            break
        except Exception:
            time.sleep(0.1)
    monkeypatch.setenv("REDIS_URL", url)
    from app.config import get_settings
    get_settings.cache_clear()
    yield url
    proc.terminate()
    proc.wait(10)


def _burst(url: str) -> None:
    from redis import Redis
    from rq import Queue, SimpleWorker

    from app.runner import QUEUE
    conn = Redis.from_url(url)
    SimpleWorker([Queue(QUEUE, connection=conn)], connection=conn).work(burst=True)


def test_rq_end_to_end(redis_url: str, user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    assert user.post(f"/api/calls/{cid}/process", headers=csrf(user)).status_code == 202
    assert user.get(f"/api/calls/{cid}").json()["status"] == "queued"
    _burst(redis_url)
    assert user.get(f"/api/calls/{cid}").json()["status"] == "awaiting_counterpart"
    user.post(f"/api/calls/{cid}/counterpart", json={"speaker": "S2"}, headers=csrf(user))
    _burst(redis_url)
    assert user.get(f"/api/calls/{cid}").json()["status"] == "done"


def test_delete_cancels_queued_job(redis_url: str, user: TestClient, fake_engine,
                                   tmp_path: Path):
    from redis import Redis
    from rq import Queue

    from app.runner import QUEUE
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    q = Queue(QUEUE, connection=Redis.from_url(redis_url))
    assert q.count == 1
    assert user.delete(f"/api/calls/{cid}", headers=csrf(user)).status_code == 204
    assert q.count == 0


def test_queue_down_is_503(user: TestClient, monkeypatch: pytest.MonkeyPatch,
                           tmp_path: Path):
    from app.config import get_settings
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    get_settings.cache_clear()
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    r = user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    assert r.status_code == 503
    assert user.get(f"/api/calls/{cid}").json()["status"] == "failed"
