"""The blinding rules of the beta evaluation mode."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.models import Call, MomentRow
from tests.conftest import create_call, csrf, make_audio, run_to_done, upload

# Field names and words that would tell a flagged card from a random one.
LEAKS = ("kind", "cues", "channels", "confidence", "said", "showed", "flagged", "control",
         "random", "comparison", "score", "quality_flags", "mismatch", "diverg",
         "moved differently")
CARD_KEYS = {"id", "start_s", "end_s", "quote", "before", "after", "clip_url", "rating"}


def kinds(cid: str) -> dict[str, str]:
    with session_scope() as db:
        return {m.id: m.kind for m in db.execute(
            select(MomentRow).where(MomentRow.call_id == cid)).scalars()}


def raw_get(c: TestClient, url: str) -> str:
    r = c.get(url)
    assert r.status_code == 200, r.text
    return r.text


def assert_no_leak(text: str) -> None:
    low = text.lower()
    for word in LEAKS:
        assert not re.search(r"\b" + re.escape(word), low), word


def test_unrevealed_debrief_leaks_nothing(done_call: str, user: TestClient):
    k = kinds(done_call)
    assert "flagged" in k.values() and "control" in k.values()
    for url in (f"/api/calls/{done_call}/debrief", f"/api/calls/{done_call}/export.json",
                f"/api/calls/{done_call}/timeline"):
        assert_no_leak(raw_get(user, url))
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert d["eval_mode"] is True and d["revealed"] is False
    assert d["point_to_check"] is None and d["next_questions"] == []
    flagged_keys = [set(m) for m in d["moments"] if k[m["id"]] == "flagged"]
    random_keys = [set(m) for m in d["moments"] if k[m["id"]] == "control"]
    assert flagged_keys and random_keys
    assert all(s == CARD_KEYS for s in flagged_keys + random_keys)
    assert d["moments"] and len(d["moments"]) == len(k)
    tl = user.get(f"/api/calls/{done_call}/timeline").json()
    assert tl["nonverbal"] == [] and all(set(m) == {"id", "t"} for m in tl["moments"])
    assert tl["text_sentiment"]
    tr = user.get(f"/api/calls/{done_call}/transcript").json()
    assert tr and all(row["moment_id"] is None for row in tr)
    assert set(tr[0]) == {"index", "speaker", "start_s", "end_s", "text", "moment_id"}


def test_debrief_top_level_shape(done_call: str, user: TestClient):
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert set(d) == {"title", "duration_s", "source_type", "quality", "eval_mode", "revealed",
                      "summary", "point_to_check", "next_questions", "caveats", "topics",
                      "moments"}
    assert all(t["label"] in ("Positive", "Mixed", "Negative") for t in d["topics"])
    assert set(d["quality"]) == {"video", "notes"}


def test_order_is_not_by_kind(user: TestClient, fake_engine, tmp_path: Path):
    """Across several calls the flagged cards do not always come first or last."""
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    firsts = set()
    for i in range(6):
        cid = create_call(user, f"c{i}")
        upload(user, cid, wav, parts=1)
        run_to_done(user, cid)
        k = kinds(cid)
        ids = [m["id"] for m in user.get(f"/api/calls/{cid}/debrief").json()["moments"]]
        firsts.add(k[ids[0]])
        with session_scope() as db:
            db.execute(select(Call)).first()
    assert firsts == {"flagged", "control"}


def test_reveal_after_every_moment_is_rated(done_call: str, user: TestClient,
                                            other: TestClient):
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    ids = [m["id"] for m in d["moments"]]
    r = other.post("/api/feedback", json={"moment_id": ids[0], "rating": "yes"},
                   headers=csrf(other))
    assert r.status_code == 404
    for mid in ids[:-1]:
        r = user.post("/api/feedback", json={"moment_id": mid, "rating": "yes"},
                      headers=csrf(user))
        assert r.status_code == 200 and r.json()["revealed"] is False
        # rating twice is an upsert and does not count twice
        user.post("/api/feedback", json={"moment_id": mid, "rating": "no", "comment": "ok"},
                  headers=csrf(user))
    half = user.get(f"/api/calls/{done_call}/debrief").json()
    assert half["revealed"] is False
    assert [m["rating"] for m in half["moments"]][:-1] == ["no"] * (len(ids) - 1)
    assert_no_leak(json.dumps(half))
    r = user.post("/api/feedback", json={"moment_id": ids[-1], "rating": "unsure"},
                  headers=csrf(user))
    assert r.json()["revealed"] is True
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    assert d["revealed"] is True and d["summary"] and d["next_questions"]
    k = kinds(done_call)
    for m in d["moments"]:
        if k[m["id"]] == "flagged":
            assert m["kind"] == "flagged"
            assert {"channels", "confidence", "cues", "said", "showed"} <= set(m)
            assert m["confidence"] in ("high", "medium", "low")
        else:
            assert m["kind"] == "random" and "cues" not in m and "confidence" not in m
    tl = user.get(f"/api/calls/{done_call}/timeline").json()
    assert tl["nonverbal"] and all("kind" in m for m in tl["moments"])
    tr = user.get(f"/api/calls/{done_call}/transcript").json()
    assert any(row["moment_id"] for row in tr)


def test_feedback_validation(done_call: str, user: TestClient):
    mid = user.get(f"/api/calls/{done_call}/debrief").json()["moments"][0]["id"]
    r = user.post("/api/feedback", json={"moment_id": mid, "rating": "maybe"}, headers=csrf(user))
    assert r.status_code == 422
    r = user.post("/api/feedback", json={"moment_id": mid, "rating": "yes", "comment": "x" * 501},
                  headers=csrf(user))
    assert r.status_code == 422
    r = user.post("/api/feedback/call", json={"call_id": done_call, "useful": 6},
                  headers=csrf(user))
    assert r.status_code == 422
    for useful in (4, 5):
        r = user.post("/api/feedback/call", json={"call_id": done_call, "useful": useful},
                      headers=csrf(user))
        assert r.status_code == 200


@pytest.fixture
def no_eval(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    monkeypatch.setenv("EVAL_MODE", "false")
    get_settings.cache_clear()


def test_eval_off_shows_flagged_only_revealed(no_eval, user: TestClient, fake_engine,
                                              tmp_path: Path):
    wav = tmp_path / "call.wav"
    fake_engine["utts"] = make_audio(wav)
    cid = create_call(user)
    upload(user, cid, wav)
    run_to_done(user, cid)
    k = kinds(cid)
    d = user.get(f"/api/calls/{cid}/debrief").json()
    assert d["eval_mode"] is False and d["revealed"] is True
    assert d["moments"] and all(k[m["id"]] == "flagged" for m in d["moments"])
    assert all("cues" in m for m in d["moments"])
    assert d["point_to_check"] and d["point_to_check"]["at_s"] is not None
    control = next(mid for mid, kind in k.items() if kind == "control")
    r = user.post("/api/feedback", json={"moment_id": control, "rating": "yes"},
                  headers=csrf(user))
    assert r.status_code == 404
    assert user.get("/api/calls").json()[0]["moment_count"] == len(d["moments"])
