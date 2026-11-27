"""Security review: limits that cannot be bypassed, atomic job start, a non-blocking upload
route, deletes that wait for the job, and the orphan sweep."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import media, runner, storage
from app.config import get_settings
from app.db import session_scope
from app.jobs import retention
from app.models import Call
from app.routers import calls
from tests.conftest import CONSENT, create_call, csrf, make_audio, upload

# ---------------------------------------------------------------- 2. daily limit and quota


def test_daily_limit_counts_deleted_calls(user: TestClient):
    for i in range(10):
        cid = create_call(user, f"c{i}")
        assert user.delete(f"/api/calls/{cid}", headers=csrf(user)).status_code == 204
    r = user.post("/api/calls", json={"title": "x", "consent": CONSENT}, headers=csrf(user))
    assert r.status_code == 429 and r.json()["detail"] == "daily_limit"


def test_delete_all_data_does_not_reset_daily_limit(user: TestClient):
    for i in range(10):
        create_call(user, f"c{i}")
    assert user.delete("/api/me/data", headers=csrf(user)).status_code == 204
    r = user.post("/api/calls", json={"title": "x", "consent": CONSENT}, headers=csrf(user))
    assert r.status_code == 429


def _quota(monkeypatch: pytest.MonkeyPatch, mb: int) -> None:
    monkeypatch.setenv("USER_QUOTA_MB", str(mb))
    get_settings.cache_clear()


def test_quota_covers_uploads_in_progress(user: TestClient, monkeypatch: pytest.MonkeyPatch):
    _quota(monkeypatch, 1)
    a, b = create_call(user, "a"), create_call(user, "b")
    h = {**csrf(user), "X-Filename": "a.wav", "X-Total-Chunks": "2"}
    chunk = b"a" * (600 * 1024)
    assert user.put(f"/api/calls/{a}/chunks/0", content=chunk, headers=h).status_code == 200
    r = user.put(f"/api/calls/{b}/chunks/0", content=chunk, headers=h)
    assert r.status_code == 413 and r.json() == {"detail": "quota_exceeded"}
    # sending the same chunk again replaces it, so it does not count twice
    assert user.put(f"/api/calls/{a}/chunks/0", content=chunk, headers=h).status_code == 200
    assert user.delete(f"/api/calls/{a}", headers=csrf(user)).status_code == 204
    assert user.put(f"/api/calls/{b}/chunks/0", content=chunk, headers=h).status_code == 200


def test_quota_covers_stored_files(user: TestClient, tmp_path: Path,
                                   monkeypatch: pytest.MonkeyPatch):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    size = wav.stat().st_size
    _quota(monkeypatch, -(-(size + 512 * 1024) // (1024 * 1024)))
    a = create_call(user, "a")
    upload(user, a, wav, parts=1)
    assert storage.source_path(a, "wav").exists()
    b = create_call(user, "b")
    r = user.put(f"/api/calls/{b}/chunks/0", content=b"a" * (1024 * 1024),
                 headers={**csrf(user), "X-Filename": "b.wav", "X-Total-Chunks": "2"})
    assert r.status_code == 413 and r.json()["detail"] == "quota_exceeded"


# ---------------------------------------------------------------- 3. atomic queued


def _ready_calls(user: TestClient, tmp_path: Path, n: int) -> list[str]:
    wav = tmp_path / "call.wav"
    make_audio(wav)
    ids = []
    for i in range(n):
        cid = create_call(user, f"c{i}")
        upload(user, cid, wav, parts=1)
        ids.append(cid)
    return ids


@pytest.fixture
def slow_start(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """No job really runs, and the checks before the start are slowed to open a race."""
    enqueued: list[str] = []
    lock = threading.Lock()

    def fake_enqueue(call_id: str) -> str:
        with lock:
            enqueued.append(call_id)
        return f"fake-{call_id}"

    real = calls.consent_ok

    def slow_consent(call: Call) -> bool:
        time.sleep(0.2)
        return real(call)

    real_count = calls._running_jobs

    def slow_count(db: Any, user: Any) -> int:
        n = real_count(db, user)
        time.sleep(0.2)  # the gap between counting and starting is where the race lives
        return n

    monkeypatch.setattr(runner, "enqueue", fake_enqueue)
    monkeypatch.setattr(calls, "consent_ok", slow_consent)
    monkeypatch.setattr(calls, "_running_jobs", slow_count)
    return enqueued


def test_parallel_process_respects_job_limit(user: TestClient, tmp_path: Path,
                                             slow_start: list[str]):
    ids = _ready_calls(user, tmp_path, 6)
    with ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda cid: user.post(f"/api/calls/{cid}/process",
                                                  headers=csrf(user)).status_code, ids))
    assert sorted(codes) == [202, 202, 429, 429, 429, 429]
    assert len(slow_start) == 2


def test_same_call_twice_enqueues_once(user: TestClient, tmp_path: Path,
                                       slow_start: list[str]):
    (cid,) = _ready_calls(user, tmp_path, 1)
    with ThreadPoolExecutor(2) as ex:
        codes = list(ex.map(lambda _: user.post(f"/api/calls/{cid}/process",
                                                headers=csrf(user)).status_code, range(2)))
    assert sorted(codes) == [202, 409]
    assert slow_start == [cid]


# ---------------------------------------------------------------- 4. upload off the loop


def test_health_answers_while_assembling(user: TestClient, tmp_path: Path,
                                         monkeypatch: pytest.MonkeyPatch):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    started = threading.Event()
    real = media.probe

    def slow_probe(path: Path, ext: str) -> media.MediaInfo:
        started.set()
        time.sleep(1.5)
        return real(path, ext)

    monkeypatch.setattr(media, "probe", slow_probe)
    out: list[Any] = []
    t = threading.Thread(target=lambda: out.append(user.put(
        f"/api/calls/{cid}/chunks/0", content=wav.read_bytes(),
        headers={**csrf(user), "X-Total-Chunks": "1", "X-Filename": "call.wav"})))
    t.start()
    assert started.wait(10)
    t0 = time.monotonic()
    r = user.get("/api/health")
    elapsed = time.monotonic() - t0
    t.join(10)
    assert r.status_code == 200 and elapsed < 0.5, elapsed
    assert out[0].status_code == 200 and out[0].json()["complete"] is True


def test_two_final_chunks_assemble_once(user: TestClient, tmp_path: Path,
                                        monkeypatch: pytest.MonkeyPatch):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    data = wav.read_bytes()
    cid = create_call(user)
    h = {**csrf(user), "X-Total-Chunks": "2", "X-Filename": "call.wav"}
    assert user.put(f"/api/calls/{cid}/chunks/0", content=data[:1000],
                    headers=h).status_code == 200
    probes: list[Path] = []
    real = media.probe

    def slow_probe(path: Path, ext: str) -> media.MediaInfo:
        probes.append(path)
        time.sleep(0.5)
        return real(path, ext)

    monkeypatch.setattr(media, "probe", slow_probe)
    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(lambda _: user.put(f"/api/calls/{cid}/chunks/1",
                                             content=data[1000:], headers=h), range(2)))
    assert [r.status_code for r in res] == [200, 200]
    assert all(r.json()["complete"] for r in res)
    assert len(probes) == 1
    assert storage.source_path(cid, "wav").read_bytes() == data


# ---------------------------------------------------------------- 6. delete waits, orphans


def test_delete_waits_until_the_job_stopped(user: TestClient, fake_engine: dict[str, Any],
                                            tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from sixthai import speech

    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    started = threading.Event()

    def slow_transcribe(*a: Any, **k: Any) -> Any:
        started.set()
        for _ in range(200):  # keeps working until the row is gone, then a bit longer
            with session_scope() as db:
                if db.get(Call, cid) is None:
                    break
            time.sleep(0.05)
        time.sleep(0.3)
        storage.work_dir(cid).mkdir(parents=True, exist_ok=True)
        (storage.work_dir(cid) / "late.bin").write_bytes(b"x")
        return fake_engine["utts"]

    monkeypatch.setattr(speech, "transcribe", slow_transcribe)
    assert user.post(f"/api/calls/{cid}/process", headers=csrf(user)).status_code == 202
    assert started.wait(10)
    assert user.delete(f"/api/calls/{cid}", headers=csrf(user)).status_code == 204
    t = runner._threads.get(cid)
    assert t is not None and not t.is_alive()
    assert not storage.call_dir(cid).exists() and not storage.clips_dir(cid).exists()


def test_retention_sweeps_orphan_folders(user: TestClient, env: Path):
    keep = create_call(user)
    storage.call_dir(keep).mkdir(parents=True)
    (storage.call_dir(keep) / "source.wav").write_bytes(b"x")
    orphan = "ab" * 16
    for d in (storage.call_dir(orphan), storage.clips_dir(orphan)):
        d.mkdir(parents=True)
        (d / "file.bin").write_bytes(b"x")
    stray = get_settings().uploads_dir / "not-a-call"
    stray.mkdir()
    assert retention.sweep_orphans() == 2
    assert not storage.call_dir(orphan).exists() and not storage.clips_dir(orphan).exists()
    assert storage.call_dir(keep).exists() and stray.exists()
    assert retention.main() == 0
