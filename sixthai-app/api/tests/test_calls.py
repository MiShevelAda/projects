from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.db import session_scope
from app.models import Call
from tests.conftest import CONSENT, create_call, csrf, make_audio, upload


@pytest.mark.parametrize("consent", [None, {"informed": True}, {**CONSENT, "terms": False},
                                     {**CONSENT, "external_party": False}])
def test_create_needs_all_consent(user: TestClient, consent):
    body = {"title": "t", "language": "en"}
    if consent is not None:
        body["consent"] = consent
    r = user.post("/api/calls", json=body, headers=csrf(user))
    assert r.status_code == 422 and r.json() == {"detail": "consent_required"}


def test_create_stores_consent_and_timestamp(user: TestClient):
    cid = create_call(user)
    with session_scope() as db:
        c = db.get(Call, cid)
        assert c is not None
        assert c.consent_informed and c.consent_external_party and c.consent_terms
        assert c.consent_at is not None and c.status == "created"


def test_requires_login(env):
    from tests.conftest import _client
    c = _client()
    assert c.get("/api/calls").status_code == 401


def test_daily_limit(user: TestClient):
    for i in range(10):
        create_call(user, f"c{i}")
    r = user.post("/api/calls", json={"title": "x", "consent": CONSENT}, headers=csrf(user))
    assert r.status_code == 429


def test_other_users_call_is_404(user: TestClient, other: TestClient, admin: TestClient):
    cid = create_call(user)
    for c in (other, admin):
        assert c.get(f"/api/calls/{cid}").status_code == 404
        assert c.delete(f"/api/calls/{cid}", headers=csrf(c)).status_code == 404
        assert c.post(f"/api/calls/{cid}/process", headers=csrf(c)).status_code == 404
        assert c.get(f"/api/calls/{cid}/debrief").status_code == 404
        r = c.put(f"/api/calls/{cid}/chunks/0", content=b"x",
                  headers={**csrf(c), "X-Total-Chunks": "1", "X-Filename": "a.wav"})
        assert r.status_code == 404
    assert other.get("/api/calls").json() == []
    assert user.get(f"/api/calls/{'f' * 32}").status_code == 404


def test_upload_and_status(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    r = upload(user, cid, wav)
    assert r.json()["complete"] is True
    st = user.get(f"/api/calls/{cid}").json()
    assert st["status"] == "uploading" and st["source_type"] == "audio"
    assert st["duration_s"] > 10 and st["speakers"] == [] and st["counterpart"] is None
    assert set(st) == {"id", "title", "status", "step", "progress", "eta_s", "error",
                       "source_type", "duration_s", "language", "speakers", "counterpart"}
    assert storage.source_path(cid, "wav").exists()
    assert not list(storage.chunk_dir(cid).glob("*.part"))
    # a repeated chunk after assembly is a no-op
    r = user.put(f"/api/calls/{cid}/chunks/1", content=b"zz",
                 headers={**csrf(user), "X-Total-Chunks": "3", "X-Filename": "call.wav"})
    assert r.status_code == 200 and r.json()["complete"] is True
    listed = user.get("/api/calls").json()
    assert listed[0]["id"] == cid and set(listed[0]) == {
        "id", "title", "created_at", "duration_s", "status", "source_type", "moment_count"}


def test_chunk_idempotent_and_incomplete_process_is_409(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    data = wav.read_bytes()
    cid = create_call(user)
    h = {**csrf(user), "X-Total-Chunks": "2", "X-Filename": "call.wav"}
    for _ in range(2):
        r = user.put(f"/api/calls/{cid}/chunks/0", content=data[:1000], headers=h)
        assert r.status_code == 200 and r.json()["received"] == 1
    assert user.post(f"/api/calls/{cid}/process", headers=csrf(user)).status_code == 409
    r = user.put(f"/api/calls/{cid}/chunks/1", content=data[1000:], headers=h)
    assert r.json()["complete"] is True


def test_fake_media_is_rejected(user: TestClient):
    cid = create_call(user)
    r = user.put(f"/api/calls/{cid}/chunks/0", content=b"this is not audio" * 100,
                 headers={**csrf(user), "X-Total-Chunks": "1", "X-Filename": "evil.mp4"})
    assert r.status_code == 415
    assert not storage.call_dir(cid).joinpath("source.mp4").exists()
    assert user.get(f"/api/calls/{cid}").json()["status"] == "created"


def test_wav_named_mp3_is_rejected(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    r = user.put(f"/api/calls/{cid}/chunks/0", content=wav.read_bytes(),
                 headers={**csrf(user), "X-Total-Chunks": "1", "X-Filename": "call.mp3"})
    assert r.status_code == 415


@pytest.mark.parametrize("name", ["x.exe", "noext", "../../etc/passwd", "a.wav/../../b"])
def test_bad_extension_or_traversal(user: TestClient, name: str, env: Path):
    cid = create_call(user)
    r = user.put(f"/api/calls/{cid}/chunks/0", content=b"abc",
                 headers={**csrf(user), "X-Total-Chunks": "1", "X-Filename": name})
    assert r.status_code == 415
    assert not (env.parent / "etc").exists()


def test_traversal_in_filename_cannot_escape(user: TestClient, tmp_path: Path, env: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    r = user.put(f"/api/calls/{cid}/chunks/0", content=wav.read_bytes(),
                 headers={**csrf(user), "X-Total-Chunks": "1",
                          "X-Filename": "../../../../tmp/owned.wav"})
    assert r.status_code == 200
    files = [p for p in env.rglob("*") if p.is_file() and p.suffix == ".wav"]
    assert files == [storage.source_path(cid, "wav")]


def test_chunk_limits(user: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.config import get_settings
    cid = create_call(user)
    h = {**csrf(user), "X-Filename": "a.wav"}
    r = user.put(f"/api/calls/{cid}/chunks/5", content=b"a", headers={**h, "X-Total-Chunks": "2"})
    assert r.status_code == 422
    r = user.put(f"/api/calls/{cid}/chunks/0", content=b"", headers={**h, "X-Total-Chunks": "2"})
    assert r.status_code == 422
    r = user.put(f"/api/calls/{cid}/chunks/0", content=b"a" * (8 * 1024 * 1024 + 1),
                 headers={**h, "X-Total-Chunks": "2"})
    assert r.status_code == 413
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    r = user.put(f"/api/calls/{cid}/chunks/0", content=b"a" * (600 * 1024),
                 headers={**h, "X-Total-Chunks": "2"})
    assert r.status_code == 200
    r = user.put(f"/api/calls/{cid}/chunks/1", content=b"a" * (600 * 1024),
                 headers={**h, "X-Total-Chunks": "2"})
    assert r.status_code == 413
    r = user.put(f"/api/calls/{cid}/chunks/1", content=b"a", headers={**h, "X-Total-Chunks": "3"})
    assert r.status_code == 422


def test_process_rechecks_consent(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    with session_scope() as db:
        c = db.get(Call, cid)
        assert c is not None
        c.consent_terms = False
        db.commit()
    r = user.post(f"/api/calls/{cid}/process", headers=csrf(user))
    assert r.status_code == 422 and r.json()["detail"] == "consent_required"


def test_running_job_limit(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    ids = []
    for i in range(3):
        cid = create_call(user, f"c{i}")
        upload(user, cid, wav, parts=1)
        ids.append(cid)
    with session_scope() as db:
        for cid in ids[:2]:
            c = db.get(Call, cid)
            assert c is not None
            c.status = "processing"
        db.commit()
    r = user.post(f"/api/calls/{ids[2]}/process", headers=csrf(user))
    assert r.status_code == 429


def test_counterpart_only_when_awaiting(user: TestClient):
    cid = create_call(user)
    r = user.post(f"/api/calls/{cid}/counterpart", json={"speaker": "S2"}, headers=csrf(user))
    assert r.status_code == 409


def test_results_before_done_are_409(user: TestClient):
    cid = create_call(user)
    for path in ("debrief", "transcript", "timeline", "export.json"):
        assert user.get(f"/api/calls/{cid}/{path}").status_code == 409
