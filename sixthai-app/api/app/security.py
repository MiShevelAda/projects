"""Passwords, session tokens, CSRF, startup secret checks and the login rate limit."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import Settings, get_settings

log = logging.getLogger("sixthai.api.security")
_hasher = PasswordHasher()
_fallback_secret = secrets.token_urlsafe(48)
SESSION_COOKIE = "session"
CSRF_COOKIE = "csrf"
CSRF_HEADER = "x-csrf-token"
MIN_SECRET_LEN = 32
MIN_ADMIN_PASSWORD_LEN = 10
PLACEHOLDER = "change-me"

# Argon2 costs memory and CPU on purpose. A burst of logins must not be able to run an
# unbounded number of them at once, so every hash and verify takes a slot.
_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None
_dummy_hash: str | None = None


def _hash_slot() -> threading.BoundedSemaphore:
    global _slots
    n = max(1, get_settings().hash_concurrency)
    with _slots_lock:
        if _slots is None or _slots[0] != n:
            _slots = (n, threading.BoundedSemaphore(n))
        return _slots[1]


def hash_password(password: str) -> str:
    with _hash_slot():
        return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    with _hash_slot():
        try:
            return bool(_hasher.verify(password_hash, password))
        except (VerificationError, InvalidHashError):
            return False


def dummy_verify(password: str) -> None:
    """Spend the same work as a real check when there is no account, so the answer time does
    not tell whether an email is registered."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = PasswordHasher().hash(secrets.token_urlsafe(16))
    verify_password(_dummy_hash, password)


def _secret() -> str:
    s = get_settings().jwt_secret
    if not s:
        return _fallback_secret
    return s


def secret_problems(s: Settings) -> list[str]:
    """What is wrong with the secrets, without ever echoing their values."""
    problems: list[str] = []
    if not s.jwt_secret:
        problems.append("JWT_SECRET is empty")
    elif len(s.jwt_secret) < MIN_SECRET_LEN:
        problems.append(f"JWT_SECRET is shorter than {MIN_SECRET_LEN} characters")
    elif PLACEHOLDER in s.jwt_secret.lower():
        problems.append("JWT_SECRET still holds the change-me placeholder")
    if s.admin_password:
        if PLACEHOLDER in s.admin_password.lower():
            problems.append("ADMIN_PASSWORD still holds the change-me placeholder")
        elif len(s.admin_password) < MIN_ADMIN_PASSWORD_LEN:
            problems.append(
                f"ADMIN_PASSWORD is shorter than {MIN_ADMIN_PASSWORD_LEN} characters")
    return problems


def check_secrets() -> None:
    """Refuse to start behind HTTPS with weak secrets. In local dev, warn instead."""
    s = get_settings()
    problems = secret_problems(s)
    if not problems:
        return
    if s.cookie_secure:
        raise RuntimeError("refusing to start with COOKIE_SECURE=true: " + "; ".join(problems))
    for p in problems:
        log.warning("INSECURE SETTING (allowed only because COOKIE_SECURE=false): %s", p)
    if not s.jwt_secret:
        log.warning("JWT_SECRET is not set: using a random key, sessions end at restart")


def make_token(user_id: str, token_version: int) -> str:
    exp = datetime.now(UTC) + timedelta(hours=get_settings().session_hours)
    return jwt.encode({"sub": user_id, "tv": int(token_version), "exp": exp}, _secret(),
                      algorithm="HS256")


def read_token(token: str) -> tuple[str, int] | None:
    """(user id, token version), or None. A token without a version is not accepted."""
    try:
        data = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    sub, tv = data.get("sub"), data.get("tv")
    if not isinstance(sub, str) or not isinstance(tv, int) or isinstance(tv, bool):
        return None
    return sub, tv


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def csrf_ok(cookie: str | None, header: str | None) -> bool:
    return bool(cookie) and bool(header) and secrets.compare_digest(str(cookie), str(header))


class RateLimiter:
    """Sliding window, in memory. One API process is assumed (see docs/API.md deviations).

    Keys whose window has passed are dropped, and the number of keys is capped, so many
    distinct emails or addresses cannot grow memory without bound."""

    def __init__(self, max_keys: int = 50_000) -> None:
        self._hits: dict[str, tuple[deque[float], float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        for k in [k for k, (q, w) in self._hits.items() if not q or q[-1] <= now - w]:
            del self._hits[k]
        if len(self._hits) >= self._max_keys:  # leave room for the key about to be added
            newest = sorted(self._hits, key=lambda k: self._hits[k][0][-1], reverse=True)
            for k in newest[self._max_keys - 1:]:
                del self._hits[k]
        self._last_sweep = now

    def hit(self, key: str, limit: int, window_s: float) -> bool:
        """Record one attempt. False when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_sweep >= min(window_s, 60.0) or len(self._hits) >= self._max_keys:
                self._sweep(now)
            q, _ = self._hits.get(key, (deque(), window_s))
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                self._hits[key] = (q, window_s)
                return False
            q.append(now)
            self._hits[key] = (q, window_s)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = RateLimiter()
