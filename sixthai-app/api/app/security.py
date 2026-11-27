"""Passwords, session tokens, CSRF and the login rate limit."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import get_settings

log = logging.getLogger("sixthai.api.security")
_hasher = PasswordHasher()
_fallback_secret = secrets.token_urlsafe(48)
SESSION_COOKIE = "session"
CSRF_COOKIE = "csrf"
CSRF_HEADER = "x-csrf-token"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _secret() -> str:
    s = get_settings().jwt_secret
    if not s:
        return _fallback_secret
    return s


def warn_if_no_secret() -> None:
    if not get_settings().jwt_secret:
        log.warning("JWT_SECRET is not set: using a random key, sessions end at restart")


def make_token(user_id: str) -> str:
    exp = datetime.now(UTC) + timedelta(hours=get_settings().session_hours)
    return jwt.encode({"sub": user_id, "exp": exp}, _secret(), algorithm="HS256")


def read_token(token: str) -> str | None:
    try:
        data = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    sub = data.get("sub")
    return sub if isinstance(sub, str) else None


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def csrf_ok(cookie: str | None, header: str | None) -> bool:
    return bool(cookie) and bool(header) and secrets.compare_digest(str(cookie), str(header))


class RateLimiter:
    """Sliding window, in memory. One API process is assumed (see docs/API.md deviations)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: float) -> bool:
        """Record one attempt. False when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = RateLimiter()
