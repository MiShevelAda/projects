from __future__ import annotations

import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import storage
from app.db import session_scope
from app.jobs import retention
from app.models import (
    Call,
    Debrief,
    Feedback,
    MomentRow,
    Speaker,
    UploadChunk,
    UtteranceRow,
    utcnow,
)
from tests.conftest import create_call, csrf, make_audio, make_video, run_to_done, upload

CHILD_TABLES = (MomentRow, UtteranceRow, Speaker, UploadChunk, Feedback)


def rows_left(cid: str) -> int:
    with session_scope() as db:
        n = sum(len(db.execute(select(t).where(t.call_id == cid)).all()) for t in CHILD_TABLES)
        return n + (db.get(Call, cid) is not None) + (db.get(Debrief, cid) is not None)


def files_left(cid: str) -> bool:
    return storage.call_dir(cid).exists() or storage.clips_dir(cid).exists()


@pytest.fixture
def video_call(user: TestClient, fake_engine, tmp_path: Path, monkeypatch) -> str:
    from app.config import get_settings
    monkeypatch.setenv("DELETE_RAW_AFTER_PROCESSING", "false")
    get_settings.cache_clear()
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    mp4 = tmp_path / "call.mp4"
    make_video(wav, mp4)
    cid = create_call(user)
    upload(user, cid, mp4)
    assert run_to_done(user, cid)["status"] == "done"
    mid = user.get(f"/api/calls/{cid}/debrief").json()["moments"][0]["id"]
    user.post("/api/feedback", json={"moment_id": mid, "rating": "yes"}, headers=csrf(user))
    assert files_left(cid) and rows_left(cid) > 1
    return cid


def test_delete_removes_files_and_rows(video_call: str, user: TestClient):
    assert storage.source_path(video_call, "mp4").exists()
    assert list(storage.clips_dir(video_call).glob("*.mp4"))
    assert user.delete(f"/api/calls/{video_call}", headers=csrf(user)).status_code == 204
    assert not files_left(video_call)
    assert rows_left(video_call) == 0
    assert user.get(f"/api/calls/{video_call}").status_code == 404


def test_delete_all_my_data(video_call: str, user: TestClient):
    second = create_call(user, "second")
    assert user.delete("/api/me/data", headers=csrf(user)).status_code == 204
    assert user.get("/api/calls").json() == []
    assert not files_left(video_call) and rows_left(video_call) == 0 and rows_left(second) == 0
    assert user.get("/api/auth/me").status_code == 200


def test_retention_deletes_expired_calls(video_call: str, user: TestClient):
    keep = create_call(user, "fresh")
    with session_scope() as db:
        c = db.get(Call, video_call)
        assert c is not None
        created = c.created_at
        assert c.delete_after == created + timedelta(days=30)
    # one day before expiry nothing goes
    assert retention.purge_expired(created + timedelta(days=29)) == 0
    assert files_left(video_call)
    # a mocked clock 31 days later: the expired call and every file of it are gone
    assert retention.purge_expired(created + timedelta(days=31)) == 2
    assert not files_left(video_call) and rows_left(video_call) == 0
    assert rows_left(keep) == 0


def test_retention_main_runs(env):
    assert retention.main() == 0


def test_settings_change_retention(user: TestClient):
    cid = create_call(user)
    assert user.get("/api/me/settings").json() == {"retention_days": 30, "language": "en"}
    r = user.put("/api/me/settings", json={"retention_days": 7, "language": "de"},
                 headers=csrf(user))
    assert r.status_code == 200
    assert user.get("/api/me/settings").json() == {"retention_days": 7, "language": "de"}
    with session_scope() as db:
        c = db.get(Call, cid)
        assert c is not None and c.delete_after == c.created_at + timedelta(days=7)
    assert user.put("/api/me/settings", json={"retention_days": 10, "language": "de"},
                    headers=csrf(user)).status_code == 422
    assert retention.purge_expired(utcnow() + timedelta(days=8)) == 1


class _Recorder:
    """Stands in for the Anthropic client and records every request it gets."""

    def __init__(self) -> None:
        from sixthai.llm import MockClient
        self.inner = MockClient()
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.inner.messages.create(**kwargs)


def _only_text_and_numbers(value: Any) -> bool:
    if isinstance(value, dict):
        return all(isinstance(k, str) and _only_text_and_numbers(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_only_text_and_numbers(v) for v in value)
    return value is None or isinstance(value, (str, int, float, bool))


def test_worker_sends_only_text_to_the_model(user: TestClient, fake_engine, tmp_path: Path,
                                             monkeypatch: pytest.MonkeyPatch, env: Path):
    from sixthai import llm
    rec = _Recorder()
    monkeypatch.setattr(llm, "get_client", lambda client=None: rec)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    mp4 = tmp_path / "call.mp4"
    make_video(wav, mp4)
    cid = create_call(user)
    upload(user, cid, mp4)
    assert run_to_done(user, cid)["status"] == "done"
    assert rec.calls, "the text layer should have been called"
    media_magic = (b"RIFF", b"ftyp", b"\x1aE\xdf\xa3", b"ID3")
    for call in rec.calls:
        assert set(call) <= {"model", "max_tokens", "system", "messages"}
        for msg in call["messages"]:
            assert isinstance(msg["content"], str)  # no image, audio or document blocks
            payload = json.loads(msg["content"].split("\n", 1)[1]) \
                if msg["role"] == "user" and "\n" in msg["content"] else None
            if payload is not None:
                assert _only_text_and_numbers(payload)
            assert str(env) not in msg["content"] and "source." not in msg["content"]
            assert not any(m.decode("latin1") in msg["content"] for m in media_magic)


def test_no_transcript_text_in_logs(user: TestClient, fake_engine, tmp_path: Path,
                                    caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.DEBUG)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    run_to_done(user, cid)
    text = caplog.text.lower()
    for phrase in ("sounds interesting", "would this price work", "send the draft"):
        assert phrase not in text
    assert "test-secret-key" not in text and "admin-password" not in text
