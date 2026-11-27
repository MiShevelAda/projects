from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import runner, storage, worker
from app.db import session_scope
from app.models import Call, Debrief, JobRun, MomentRow, UtteranceRow
from tests.conftest import create_call, csrf, make_audio, make_video, run_to_done, upload


def test_two_speakers_pause_for_counterpart(user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    r = user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    assert r.status_code == 202
    runner.wait(cid)
    st = user.get(f"/api/calls/{cid}").json()
    assert st["status"] == "awaiting_counterpart"
    labels = [s["label"] for s in st["speakers"]]
    assert labels == ["S1", "S2"]
    assert all(s["sample_quotes"] and s["utterance_count"] > 0 for s in st["speakers"])
    r = user.post(f"/api/calls/{cid}/counterpart", json={"speaker": "S9"}, headers=csrf(user))
    assert r.status_code == 422
    r = user.post(f"/api/calls/{cid}/counterpart", json={"speaker": "S2"}, headers=csrf(user))
    assert r.status_code == 202
    runner.wait(cid)
    st = user.get(f"/api/calls/{cid}").json()
    assert st["status"] == "done" and st["counterpart"] == "S2" and st["progress"] == 1.0
    with session_scope() as db:
        log = db.execute(select(JobRun).where(JobRun.call_id == cid)).scalars().all()
        steps = [e["step"] for r in log for e in r.step_log]
        assert {"transcribing", "labelling_speakers", "reading_voice", "finding_moments",
                "writing_debrief"} <= set(steps)
        kinds = [m.kind for m in db.execute(
            select(MomentRow).where(MomentRow.call_id == cid)).scalars()]
        assert kinds.count("flagged") >= 1 and kinds.count("flagged") == kinds.count("control")
        call = db.get(Call, cid)
        assert call is not None and call.processing_s is not None
    # raw source, wav and caches are gone after processing
    assert not storage.call_dir(cid).exists()
    listed = user.get("/api/calls").json()[0]
    assert listed["moment_count"] == len(kinds)


def test_one_speaker_skips_pause_with_caveat(user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "solo.wav"
    fake_engine["utts"] = make_audio(wav, speakers=("S2",))
    cid = create_call(user)
    upload(user, cid, wav)
    st = run_to_done(user, cid, counterpart=None)
    assert st["status"] == "done" and st["counterpart"] == "S2"
    d = user.get(f"/api/calls/{cid}/debrief").json()
    assert worker.ONE_SPEAKER_CAVEAT in d["caveats"]


def test_demo_mode_caveat(done_call: str, user: TestClient):
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert any("Text analysis ran in demo mode" in c for c in d["caveats"])


def test_keep_raw_when_configured(user: TestClient, fake_engine, tmp_path: Path,
                                  monkeypatch: pytest.MonkeyPatch):
    from app.config import get_settings
    monkeypatch.setenv("DELETE_RAW_AFTER_PROCESSING", "false")
    get_settings.cache_clear()
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    assert run_to_done(user, cid)["status"] == "done"
    assert storage.source_path(cid, "wav").exists()
    assert (storage.work_dir(cid) / "audio.wav").exists()


def test_video_call_gets_clips_with_range(user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    mp4 = tmp_path / "call.mp4"
    make_video(wav, mp4)
    cid = create_call(user)
    upload(user, cid, mp4)
    st = run_to_done(user, cid)
    assert st["status"] == "done" and st["source_type"] == "video"
    d = user.get(f"/api/calls/{cid}/debrief").json()
    assert d["moments"] and all(m["clip_url"] for m in d["moments"])
    assert d["quality"]["video"] in ("good", "limited")
    url = d["moments"][0]["clip_url"]
    full = user.get(url)
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4"
    part = user.get(url, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    assert part.headers["content-range"].startswith("bytes 0-99/")
    assert not storage.source_path(cid, "mp4").exists()
    assert storage.clips_dir(cid).exists()


def test_audio_call_has_no_clips(done_call: str, user: TestClient):
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert all(m["clip_url"] is None for m in d["moments"])
    assert d["quality"]["video"] == "none"
    assert user.get(f"/api/clips/{d['moments'][0]['id']}").status_code == 404


def test_clip_of_other_user_is_404(user: TestClient, other: TestClient, fake_engine,
                                   tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    mp4 = tmp_path / "call.mp4"
    make_video(wav, mp4)
    cid = create_call(user)
    upload(user, cid, mp4)
    run_to_done(user, cid)
    url = user.get(f"/api/calls/{cid}/debrief").json()["moments"][0]["clip_url"]
    assert user.get(url).status_code == 200
    assert other.get(url).status_code == 404
    assert other.get("/api/clips/nonexistent").status_code == 404


def test_failure_is_recorded(user: TestClient, fake_engine, tmp_path: Path,
                             monkeypatch: pytest.MonkeyPatch, admin: TestClient):
    from sixthai import voice

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("voice model broke")

    monkeypatch.setattr(voice, "voice_features", boom)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    st = run_to_done(user, cid)
    assert st["status"] == "failed"
    assert "reading_voice" in st["error"] and "voice model broke" not in st["error"]
    failed = admin.get("/api/admin/failed").json()
    assert failed[0]["call_id"] == cid and failed[0]["error"] == "RuntimeError at reading_voice"
    assert "voice model broke" not in failed[0]["error"]
    assert failed[0]["step_log"]
    # resumable: fix the cause and process again; finished steps are reused
    monkeypatch.undo()
    from sixthai import body, face, mapping, speech
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: pytest.fail("not cached"))
    monkeypatch.setattr(speech, "diarize", lambda wav, u, tok: u)
    monkeypatch.setattr(face, "analyse_faces", lambda *a, **k: [])
    monkeypatch.setattr(body, "analyse_body", lambda *a, **k: [])
    monkeypatch.setattr(mapping, "map_speakers_to_faces", lambda *a, **k: {})
    r = user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    assert r.status_code == 202
    runner.wait(cid)
    assert user.get(f"/api/calls/{cid}").json()["status"] == "done"


def test_missing_source_fails_with_message(user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    with session_scope() as db:
        c = db.get(Call, cid)
        assert c is not None
        c.status = "queued"
        db.commit()
    storage.source_path(cid, "wav").unlink()
    worker.process_call(cid)
    st = user.get(f"/api/calls/{cid}").json()
    assert st["status"] == "failed" and "missing" in st["error"]


def test_no_speech_fails(user: TestClient, fake_engine, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    fake_engine["utts"] = []
    cid = create_call(user)
    upload(user, cid, wav)
    st = run_to_done(user, cid)
    assert st["status"] == "failed" and "No speech" in st["error"]


def test_delete_mid_job_stops_it(user: TestClient, fake_engine, tmp_path: Path,
                                 monkeypatch: pytest.MonkeyPatch):
    import threading

    from sixthai import voice

    started, release = threading.Event(), threading.Event()
    real = voice.voice_features

    def slow(*a: Any, **k: Any) -> Any:
        started.set()
        release.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(voice, "voice_features", slow)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    runner.wait(cid)
    user.post(f"/api/calls/{cid}/counterpart", json={"speaker": "S2"}, headers=csrf(user))
    assert started.wait(30)
    assert user.delete(f"/api/calls/{cid}", headers=csrf(user)).status_code == 204
    assert not storage.call_dir(cid).exists()
    release.set()
    runner.wait(cid)
    assert user.get(f"/api/calls/{cid}").status_code == 404
    assert not storage.call_dir(cid).exists() and not storage.clips_dir(cid).exists()
    with session_scope() as db:
        for model in (MomentRow, UtteranceRow, JobRun):
            assert not db.execute(select(model).where(model.call_id == cid)).first()
        assert db.get(Debrief, cid) is None


def test_worker_ignores_unknown_call(env):
    worker.process_call("0" * 32)


def test_worker_main_without_redis(env, capsys):
    assert worker.main() == 2
