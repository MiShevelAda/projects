"""Shared fixtures: a fresh SQLite database and data folder per test, and helpers to make
users, invites and finished calls. The engine's speech model is faked; everything else in the
engine (audio, voice, events, text layer in mock mode, fusion, debrief) runs for real."""
from __future__ import annotations

import subprocess
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import (
    models,  # noqa: F401  registers the tables
    runner,
)
from app.config import get_settings
from app.security import login_limiter

SR = 16000
LINES = [
    ("S1", "so would this price work for your team", 150),
    ("S2", "yes sounds interesting", 120),
    ("S1", "great, can we sign this month", 150),
    ("S2", "um uh well maybe, let us see", 100),
    ("S1", "what would you need from us", 150),
    ("S2", "makes sense, let's do it", 125),
    ("S1", "good, I will send the draft", 150),
    ("S2", "sounds good", 120),
    ("S1", "anything else on price", 150),
    ("S2", "no that is fine", 120),
]
REPEATS = 3


def make_audio(path: Path, speakers: tuple[str, ...] = ("S1", "S2")) -> list[Any]:
    """A wav with tones in place of speech, and the utterances the fake transcriber returns."""
    from sixthai.types import Utterance, Word

    chunks: list[np.ndarray] = []
    utts: list[Any] = []
    t = 0.0
    lines = [ln for ln in LINES * REPEATS if ln[0] in speakers]
    for i, (spk, text, f0) in enumerate(lines):
        gap = 3.5 if i == 5 else 0.6
        chunks.append(np.zeros(int(SR * gap)))
        t += gap
        dur = 1.6
        x = np.arange(int(SR * dur)) / SR
        chunks.append(0.3 * np.sin(2 * np.pi * f0 * x))
        words = text.split()
        step = dur / len(words)
        ws = [Word(w, t + k * step, t + (k + 1) * step) for k, w in enumerate(words)]
        utts.append(Utterance(i, spk, t, t + dur, text, ws))
        t += dur
    sig = np.concatenate(chunks)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes((sig * 32767).astype(np.int16).tobytes())
    return utts


def make_video(wav: Path, mp4: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=320x240:rate=25", "-i", str(wav), "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(mp4)], check=True)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    data = tmp_path / "data"
    data.mkdir()
    for k in ("REDIS_URL", "ANTHROPIC_API_KEY", "DATABASE_URL", "JWT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-for-unit-tests-only-0123456789")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-password-1")
    monkeypatch.setenv("MIGRATE_ON_START", "false")
    monkeypatch.setenv("STOP_WAIT_S", "3")
    monkeypatch.setenv("HF_HUB_DISABLE_XET", "1")
    get_settings.cache_clear()
    app_db.reset_caches()
    login_limiter.clear()
    app_db.Base.metadata.create_all(app_db.get_engine())
    yield data
    app_db.get_engine().dispose()
    app_db.reset_caches()
    get_settings.cache_clear()


def _client() -> TestClient:
    from app.main import create_app

    c = TestClient(create_app())
    c.__enter__()
    c.get("/api/health")  # picks up the csrf cookie
    return c


def csrf(c: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": c.cookies.get("csrf") or ""}


@pytest.fixture
def admin(env: Path) -> Iterator[TestClient]:
    c = _client()
    r = c.post("/api/auth/login", json={"email": "admin@example.com",
                                        "password": "admin-password-1"}, headers=csrf(c))
    assert r.status_code == 200, r.text
    yield c
    c.__exit__(None, None, None)


def invite(admin: TestClient, max_uses: int = 5) -> str:
    r = admin.post("/api/admin/invites", json={"max_uses": max_uses, "expires_days": 7},
                   headers=csrf(admin))
    assert r.status_code == 200, r.text
    return str(r.json()["code"])


def new_user(admin: TestClient, email: str) -> TestClient:
    code = invite(admin)
    c = _client()
    r = c.post("/api/auth/signup", json={"email": email, "password": "long-password-1",
                                         "invite_code": code}, headers=csrf(c))
    assert r.status_code == 201, r.text
    return c


@pytest.fixture
def user(admin: TestClient) -> Iterator[TestClient]:
    c = new_user(admin, "user@example.com")
    yield c
    c.__exit__(None, None, None)


@pytest.fixture
def other(admin: TestClient) -> Iterator[TestClient]:
    c = new_user(admin, "other@example.com")
    yield c
    c.__exit__(None, None, None)


CONSENT = {"informed": True, "external_party": True, "terms": True}


def create_call(c: TestClient, title: str = "Pricing call") -> str:
    r = c.post("/api/calls", json={"title": title, "language": "en", "consent": CONSENT},
               headers=csrf(c))
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def upload(c: TestClient, call_id: str, path: Path, parts: int = 3) -> Any:
    data = path.read_bytes()
    size = -(-len(data) // parts)
    r = None
    for n in range(parts):
        r = c.put(f"/api/calls/{call_id}/chunks/{n}", content=data[n * size:(n + 1) * size],
                  headers={**csrf(c), "X-Total-Chunks": str(parts), "X-Filename": path.name})
        assert r.status_code == 200, r.text
    return r


@pytest.fixture
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake speech-to-text and the video models; the rest of the engine is real."""
    from sixthai import body, face, mapping, speech

    state: dict[str, Any] = {"utts": []}
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: state["utts"])
    monkeypatch.setattr(speech, "diarize", lambda wav, u, tok: u)
    monkeypatch.setattr(face, "analyse_faces", lambda *a, **k: [])
    monkeypatch.setattr(body, "analyse_body", lambda *a, **k: [])
    monkeypatch.setattr(mapping, "map_speakers_to_faces", lambda *a, **k: {})
    return state


def run_to_done(c: TestClient, call_id: str, counterpart: str | None = "S2") -> dict[str, Any]:
    r = c.post(f"/api/calls/{call_id}/process", headers=csrf(c))
    assert r.status_code == 202, r.text
    runner.wait(call_id)
    st = c.get(f"/api/calls/{call_id}").json()
    if st["status"] == "awaiting_counterpart" and counterpart:
        r = c.post(f"/api/calls/{call_id}/counterpart", json={"speaker": counterpart},
                   headers=csrf(c))
        assert r.status_code == 202, r.text
        runner.wait(call_id)
        st = c.get(f"/api/calls/{call_id}").json()
    return dict(st)


@pytest.fixture
def done_call(user: TestClient, fake_engine: dict[str, Any], tmp_path: Path) -> str:
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    st = run_to_done(user, cid)
    assert st["status"] == "done", st
    return cid
