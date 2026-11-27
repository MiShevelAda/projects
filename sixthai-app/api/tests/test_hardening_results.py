"""Security review: no rating after reveal, blind stats, balanced moments, media hardening,
short raw retention for stalled calls, infra and the pinned lock file."""
from __future__ import annotations

import re
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import media, storage
from app.config import get_settings
from app.db import session_scope
from app.jobs import retention
from app.models import Call, MomentRow, utcnow
from tests.conftest import create_call, csrf, make_audio, make_video, run_to_done, upload

ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------- 5. reveal


def test_feedback_after_reveal_is_409(done_call: str, user: TestClient, admin: TestClient):
    ids = [m["id"] for m in user.get(f"/api/calls/{done_call}/debrief").json()["moments"]]
    for mid in ids:
        r = user.post("/api/feedback", json={"moment_id": mid, "rating": "yes"},
                      headers=csrf(user))
        assert r.status_code == 200
    assert r.json()["revealed"] is True
    r = user.post("/api/feedback", json={"moment_id": ids[0], "rating": "no"},
                  headers=csrf(user))
    assert r.status_code == 409 and r.json() == {"detail": "already_revealed"}
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert [m["rating"] for m in d["moments"]] == ["yes"] * len(ids)
    assert admin.get("/api/admin/stats").json()["feedback"]["rated"] == len(ids)


def test_stats_ignore_ratings_made_with_details_visible(user: TestClient, admin: TestClient,
                                                       fake_engine: dict[str, Any],
                                                       tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EVAL_MODE", "false")
    get_settings.cache_clear()
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    assert run_to_done(user, cid)["status"] == "done"
    moments = user.get(f"/api/calls/{cid}/debrief").json()["moments"]
    assert moments
    for m in moments:  # without eval mode the details are shown from the start
        r = user.post("/api/feedback", json={"moment_id": m["id"], "rating": "yes"},
                      headers=csrf(user))
        assert r.status_code == 200
    fb = admin.get("/api/admin/stats").json()["feedback"]
    assert fb["rated"] == 0 and fb["n_flagged"] == 0


# ---------------------------------------------------------------- balanced moments


def test_eval_mode_trims_flagged_to_controls(user: TestClient, fake_engine: dict[str, Any],
                                             tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from sixthai import run as engine_run

    real = engine_run.run_phase2
    seen: dict[str, Any] = {}

    def one_control_less(*a: Any, **k: Any) -> Any:
        p2 = real(*a, **k)
        ms = list(p2["moments"])
        controls = [m for m in ms if m.kind == "control"]
        seen["flagged"] = sorted((m.score for m in ms if m.kind == "flagged"), reverse=True)
        p2["moments"] = [m for m in ms if m is not controls[0]]
        seen["controls"] = len(controls) - 1
        return p2

    monkeypatch.setattr(engine_run, "run_phase2", one_control_less)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    assert run_to_done(user, cid)["status"] == "done"
    with session_scope() as db:
        rows = db.execute(select(MomentRow).where(MomentRow.call_id == cid)).scalars().all()
    flagged = sorted((r.score for r in rows if r.kind == "flagged"), reverse=True)
    controls = [r for r in rows if r.kind == "control"]
    assert len(flagged) == len(controls) == seen["controls"]
    assert flagged == pytest.approx(seen["flagged"][:len(flagged)])
    assert len(user.get(f"/api/calls/{cid}/debrief").json()["moments"]) == 2 * len(flagged)


# ---------------------------------------------------------------- job error text


def test_admin_error_text_is_type_and_step_only(user: TestClient, admin: TestClient,
                                                fake_engine: dict[str, Any], tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch):
    from sixthai import voice

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("words from the call: would this price work")

    monkeypatch.setattr(voice, "voice_features", boom)
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    assert run_to_done(user, cid)["status"] == "failed"
    failed = admin.get("/api/admin/failed").json()
    assert failed[0]["error"] == "RuntimeError at reading_voice"


# ---------------------------------------------------------------- media hardening


def test_probe_restricts_protocols_and_forces_demuxer(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch):
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **k: Any) -> Any:
        seen.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(media.subprocess, "run", fake_run)
    expected = {"mp4": "mov", "mov": "mov", "m4a": "mov", "webm": "matroska",
                "mkv": "matroska", "mp3": "mp3", "wav": "wav"}
    for ext, demuxer in expected.items():
        with pytest.raises(media.MediaError):
            media.probe(tmp_path / f"a.{ext}", ext)
        cmd = seen[-1]
        assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
        assert cmd[cmd.index("-f") + 1] == demuxer
    media.cut_clip(tmp_path / "a.mp4", tmp_path / "c" / "x.mp4", 1.0)
    cmd = seen[-1]
    i = cmd.index("-i")
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd.index("-protocol_whitelist") < i and cmd[cmd.index("-f") + 1] == "mov"
    assert cmd.index("-f") < i


def test_probe_caps_duration_and_resolution(env: Path, tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch):
    out = tmp_path / "v.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=2", "-f", "lavfi", "-i",
                    "sine=duration=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(out)], check=True)
    monkeypatch.setenv("MAX_MEDIA_DURATION_S", "1")
    get_settings.cache_clear()
    with pytest.raises(media.MediaError, match="media_too_long") as e:
        media.probe(out, "mov")
    assert e.value.status == 413
    monkeypatch.setenv("MAX_MEDIA_DURATION_S", "7200")
    monkeypatch.setenv("MAX_VIDEO_WIDTH", "100")
    get_settings.cache_clear()
    with pytest.raises(media.MediaError, match="resolution_too_large") as e:
        media.probe(out, "mov")
    assert e.value.status == 413
    monkeypatch.setenv("MAX_VIDEO_WIDTH", "4096")
    monkeypatch.setenv("MAX_VIDEO_HEIGHT", "100")
    get_settings.cache_clear()
    with pytest.raises(media.MediaError, match="resolution_too_large"):
        media.probe(out, "mov")


def test_too_long_upload_is_413(user: TestClient, tmp_path: Path,
                                monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_MEDIA_DURATION_S", "5")
    get_settings.cache_clear()
    wav = tmp_path / "call.wav"
    make_audio(wav)
    cid = create_call(user)
    r = user.put(f"/api/calls/{cid}/chunks/0", content=wav.read_bytes(),
                 headers={**csrf(user), "X-Total-Chunks": "1", "X-Filename": "call.wav"})
    assert r.status_code == 413 and r.json() == {"detail": "media_too_long"}
    assert user.get(f"/api/calls/{cid}").json()["status"] == "created"


# ---------------------------------------------------------------- raw retention


def _age(cid: str, status: str, days: float) -> None:
    with session_scope() as db:
        c = db.get(Call, cid)
        assert c is not None
        c.status = status
        c.updated_at = utcnow() - timedelta(days=days)
        db.commit()


def test_raw_of_stalled_calls_goes_after_the_short_cap(user: TestClient, tmp_path: Path):
    wav = tmp_path / "call.wav"
    make_audio(wav)
    old_failed, old_waiting, fresh, done = (create_call(user, t) for t in "abcd")
    for cid in (old_failed, old_waiting, fresh, done):
        upload(user, cid, wav, parts=1)
    _age(old_failed, "failed", 4)
    _age(old_waiting, "awaiting_counterpart", 4)
    _age(fresh, "failed", 1)
    _age(done, "done", 10)
    assert retention.purge_stale_raw() == 2
    for cid in (old_failed, old_waiting):
        assert not storage.call_dir(cid).exists()
        st = user.get(f"/api/calls/{cid}").json()
        assert st["status"] == "failed" and "upload" in st["error"].lower()
    assert storage.source_path(fresh, "wav").exists()
    assert storage.source_path(done, "wav").exists()


# ---------------------------------------------------------------- infra and lock file


def test_proxy_trust_is_not_everyone():
    compose = (ROOT / "infra" / "docker-compose.yml").read_text()
    assert '"--forwarded-allow-ips", "*"' not in compose
    m = re.search(r'"--forwarded-allow-ips",\s*"([^"]+)"', compose)
    assert m and m.group(1) != "*"


def test_caddy_does_not_log_the_filename():
    caddy = (ROOT / "infra" / "Caddyfile").read_text()
    assert re.search(r"request>headers>X-Filename\s+delete", caddy)


def test_lock_file_pins_the_api_dependencies():
    lock = (ROOT / "api" / "requirements.lock").read_text().splitlines()
    pins = {ln.split("==")[0].lower().replace("_", "-") for ln in lock
            if ln and not ln.startswith("#")}
    assert all("==" in ln for ln in lock if ln and not ln.startswith("#"))
    assert not any(ln.startswith("-e") or " @ " in ln for ln in lock)
    reqs = (ROOT / "api" / "requirements.txt").read_text().splitlines()
    for ln in reqs:
        ln = ln.split("#")[0].strip()
        if not ln:
            continue
        name = re.split(r"[<>=\[ ]", ln)[0].lower().replace("_", "-")
        assert name in pins, name
    docker = (ROOT / "infra" / "api.Dockerfile").read_text()
    assert "requirements.lock" in docker


def test_video_upload_still_works(user: TestClient, fake_engine: dict[str, Any],
                                  tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    mp4 = tmp_path / "call.mp4"
    make_video(wav, mp4)
    cid = create_call(user)
    upload(user, cid, mp4)
    assert run_to_done(user, cid)["status"] == "done"
    d = user.get(f"/api/calls/{cid}/debrief").json()
    assert d["moments"] and all(m["clip_url"] for m in d["moments"])
