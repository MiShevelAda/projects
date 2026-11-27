from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_scope
from app.models import Call, MomentRow
from app.routers.admin import feedback_stats
from tests.conftest import csrf


def test_admin_routes_need_admin(user: TestClient):
    for url in ("/api/admin/invites", "/api/admin/stats", "/api/admin/failed",
                "/api/admin/feedback.csv"):
        assert user.get(url).status_code == 403
    r = user.post("/api/admin/invites", json={"max_uses": 1, "expires_days": 1},
                  headers=csrf(user))
    assert r.status_code == 403


def test_invites_list(admin: TestClient):
    code = admin.post("/api/admin/invites", json={"max_uses": 2, "expires_days": 3},
                      headers=csrf(admin)).json()["code"]
    rows = admin.get("/api/admin/invites").json()
    assert rows[0]["code"] == code and rows[0]["max_uses"] == 2 and rows[0]["active"]


def test_stats_and_csv(done_call: str, user: TestClient, admin: TestClient):
    d = user.get(f"/api/calls/{done_call}/debrief").json()
    for m in d["moments"]:
        user.post("/api/feedback", json={"moment_id": m["id"], "rating": "yes",
                                         "comment": "private words"}, headers=csrf(user))
    s = admin.get("/api/admin/stats").json()
    assert s["users"] == 2 and s["calls"] == 1 and s["failed_calls"] == 0
    assert s["avg_processing_s_per_media_minute"] is not None
    fb = s["feedback"]
    assert fb["rated"] == len(d["moments"]) and fb["n_flagged"] == fb["n_random"]
    assert fb["useful_rate_flagged"] == 1.0 and fb["useful_rate_random"] == 1.0
    assert fb["bar_met"] is None
    assert set(fb["by_confidence"]) == {"high", "medium", "low"}
    assert set(fb["by_channel"]) == {"face", "voice", "body"}
    csv_text = admin.get("/api/admin/feedback.csv").text
    assert "flagged" in csv_text and "random" in csv_text
    assert "private words" not in csv_text
    for m in d["moments"]:
        assert m["quote"] not in csv_text
    # admin cannot open the user's call, transcript or clips
    assert admin.get(f"/api/calls/{done_call}/transcript").status_code == 404


def test_bar_logic(env: Path, admin: TestClient):
    """bar_met becomes a bool only with >= 10 calls and >= 30 ratings per arm."""
    from app.models import Feedback, User, utcnow
    with session_scope() as db:
        uid = db.execute(select(User.id)).scalars().first()
        assert uid is not None
        for i in range(10):
            c = Call(user_id=uid, title=f"c{i}", delete_after=utcnow(), step_log=[],
                     media_info={}, status="done")
            db.add(c)
            db.flush()
            for j in range(8):
                kind = "flagged" if j < 4 else "control"
                m = MomentRow(call_id=c.id, position=j, kind=kind, utt_index=j, start_s=j,
                              end_s=j + 1, quote="q", channels=["voice", "face"],
                              confidence="medium")
                db.add(m)
                db.flush()
                rating = "yes" if (kind == "flagged" and j < 3) or (kind == "control"
                                                                   and j == 4) else "no"
                db.add(Feedback(user_id=uid, call_id=c.id, moment_id=m.id, rating=rating))
        db.commit()
        fb = feedback_stats(db)
    assert fb["n_flagged"] == 40 and fb["n_random"] == 40
    assert fb["useful_rate_flagged"] == 0.75 and fb["useful_rate_random"] == 0.25
    assert fb["bar_met"] is True
    assert fb["by_channel"]["voice"] == 0.75 and fb["by_channel"]["body"] is None
