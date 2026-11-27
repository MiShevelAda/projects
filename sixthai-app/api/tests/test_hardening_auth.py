"""Security review: startup secrets, sessions that end, login limits and signup privacy."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import security
from app.config import get_settings
from app.db import session_scope
from app.models import InviteCode
from tests.conftest import _client, csrf, invite

ADMIN = {"email": "admin@example.com", "password": "admin-password-1"}


def _boot() -> None:
    get_settings.cache_clear()
    from app.main import create_app

    with TestClient(create_app()) as c:
        c.get("/api/health")


# ---------------------------------------------------------------- 1. startup secrets


@pytest.mark.parametrize("secret", ["", "short-secret", "change-me-" + "x" * 40])
def test_secure_mode_refuses_weak_jwt_secret(env: Path, monkeypatch: pytest.MonkeyPatch,
                                              secret: str):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("JWT_SECRET", secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        _boot()


@pytest.mark.parametrize("password", ["change-me-min-10-chars", "short1"])
def test_secure_mode_refuses_weak_admin_password(env: Path, monkeypatch: pytest.MonkeyPatch,
                                                  password: str):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        _boot()


def test_secure_mode_starts_with_strong_values(env: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    _boot()


def test_dev_mode_warns_about_weak_values(env: Path, monkeypatch: pytest.MonkeyPatch,
                                          caplog: pytest.LogCaptureFixture):
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("JWT_SECRET", "change-me-long-random")
    monkeypatch.setenv("ADMIN_PASSWORD", "change-me-min-10-chars")
    caplog.set_level(logging.WARNING)
    _boot()
    assert "JWT_SECRET" in caplog.text and "ADMIN_PASSWORD" in caplog.text
    assert "change-me-long-random" not in caplog.text


# ---------------------------------------------------------------- 7. sessions end


def test_logout_invalidates_the_old_cookie(admin: TestClient):
    old = admin.cookies.get("session")
    assert old
    assert admin.post("/api/auth/logout", headers=csrf(admin)).status_code == 204
    c = _client()
    c.cookies.set("session", old)
    assert c.get("/api/auth/me").status_code == 401
    # a fresh login works again
    r = c.post("/api/auth/login", json=ADMIN, headers=csrf(c))
    assert r.status_code == 200
    assert c.get("/api/auth/me").status_code == 200


def test_password_change_ends_other_sessions(user: TestClient):
    old = user.cookies.get("session")
    assert old
    r = user.post("/api/auth/password", json={"current_password": "wrong-password-0",
                                              "new_password": "new-long-password-2"},
                  headers=csrf(user))
    assert r.status_code == 401 and r.json()["detail"] == "invalid_credentials"
    r = user.post("/api/auth/password", json={"current_password": "long-password-1",
                                              "new_password": "new-long-password-2"},
                  headers=csrf(user))
    assert r.status_code == 204
    assert user.get("/api/auth/me").status_code == 200  # this client got a new cookie
    c = _client()
    c.cookies.set("session", old)
    assert c.get("/api/auth/me").status_code == 401
    r = c.post("/api/auth/login", json={"email": "user@example.com",
                                        "password": "new-long-password-2"}, headers=csrf(c))
    assert r.status_code == 200


def test_token_without_version_is_401(admin: TestClient):
    me = admin.get("/api/auth/me").json()
    token = jwt.encode({"sub": me["id"], "exp": datetime.now(UTC) + timedelta(hours=1)},
                       get_settings().jwt_secret, algorithm="HS256")
    c = _client()
    c.cookies.set("session", token)
    assert c.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------- 8. login


class SpyHasher:
    """Wraps the real hasher and records how many hash or verify calls run at once."""

    def __init__(self, delay: float = 0.0) -> None:
        self.inner = PasswordHasher()
        self.delay = delay
        self.verified = 0
        self.hashed = 0
        self.active = 0
        self.peak = 0
        self._lock = threading.Lock()

    def _track(self, fn: Any, *args: Any) -> Any:
        with self._lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            return fn(*args)
        finally:
            with self._lock:
                self.active -= 1

    def verify(self, h: str, p: str) -> bool:
        self.verified += 1
        return bool(self._track(self.inner.verify, h, p))

    def hash(self, p: str) -> str:
        self.hashed += 1
        return str(self._track(self.inner.hash, p))


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> SpyHasher:
    s = SpyHasher()
    monkeypatch.setattr(security, "_hasher", s)
    return s


def _limits(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    for k, v in values.items():
        monkeypatch.setenv(k, str(v))
    get_settings.cache_clear()


def _client_at(ip: str) -> Iterator[TestClient]:
    from app.main import create_app

    c = TestClient(create_app(), client=(ip, 50000))
    c.__enter__()
    c.get("/api/health")
    yield c
    c.__exit__(None, None, None)


def test_unknown_email_still_runs_a_hash_check(env: Path, spy: SpyHasher):
    c = _client()
    r = c.post("/api/auth/login", json={"email": "nobody@example.com",
                                        "password": "whatever-123"}, headers=csrf(c))
    assert r.status_code == 401 and r.json()["detail"] == "invalid_credentials"
    assert spy.verified == 1


def test_password_hashing_is_bounded(env: Path, monkeypatch: pytest.MonkeyPatch):
    _limits(monkeypatch, LOGIN_ATTEMPTS=100, LOGIN_ACCOUNT_ATTEMPTS=100, LOGIN_IP_ATTEMPTS=100)
    s = SpyHasher(delay=0.2)
    monkeypatch.setattr(security, "_hasher", s)
    c = _client()

    def attempt(_: int) -> int:
        return c.post("/api/auth/login", json={**ADMIN, "password": "wrong-password"},
                      headers=csrf(c)).status_code

    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(attempt, range(8)))
    assert codes == [401] * 8
    assert 1 <= s.peak <= 4


def test_per_account_limit_across_ips(env: Path, monkeypatch: pytest.MonkeyPatch):
    _limits(monkeypatch, LOGIN_ATTEMPTS=10, LOGIN_ACCOUNT_ATTEMPTS=3, LOGIN_IP_ATTEMPTS=100)
    codes = []
    for i in range(4):
        for c in _client_at(f"10.0.0.{i + 1}"):
            codes.append(c.post("/api/auth/login", json={**ADMIN, "password": "wrong-pass"},
                                headers=csrf(c)).status_code)
    assert codes == [401, 401, 401, 429]


def test_global_per_ip_limit(env: Path, monkeypatch: pytest.MonkeyPatch):
    _limits(monkeypatch, LOGIN_ATTEMPTS=10, LOGIN_ACCOUNT_ATTEMPTS=100, LOGIN_IP_ATTEMPTS=3)
    c = _client()
    codes = [c.post("/api/auth/login", json={"email": f"u{i}@example.com",
                                             "password": "wrong-pass"},
                    headers=csrf(c)).status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]
    assert codes[-1] == 429


def test_rate_limiter_drops_expired_keys():
    lim = security.RateLimiter()
    for i in range(1000):
        assert lim.hit(f"k{i}", 5, 0.01)
    time.sleep(0.05)
    assert lim.hit("fresh", 5, 0.01)
    assert len(lim._hits) <= 2


def test_rate_limiter_caps_key_count():
    lim = security.RateLimiter(max_keys=50)
    for i in range(500):
        lim.hit(f"k{i}", 5, 3600)
    assert len(lim._hits) <= 50
    assert lim.hit("k499", 5, 3600)  # the newest keys are kept


# ---------------------------------------------------------------- signup privacy


def test_signup_with_taken_email_is_generic(admin: TestClient, spy: SpyHasher):
    code = invite(admin, max_uses=3)
    c = _client()
    r = c.post("/api/auth/signup", json={"email": "admin@example.com",
                                         "password": "long-password-1", "invite_code": code},
               headers=csrf(c))
    assert r.status_code == 400 and r.json() == {"detail": "signup_failed"}
    assert spy.hashed == 1  # same work as a real signup
    with session_scope() as db:
        row = db.execute(select(InviteCode).where(InviteCode.code == code)).scalar_one()
        assert row.uses == 0  # the invite is not used up by a failed signup
    r = c.post("/api/auth/signup", json={"email": "new@example.com",
                                         "password": "long-password-1", "invite_code": "bad"},
               headers=csrf(c))
    assert r.status_code == 400 and r.json() == {"detail": "invite_invalid"}
    assert spy.hashed == 2
