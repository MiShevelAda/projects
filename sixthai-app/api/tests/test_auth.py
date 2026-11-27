from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import _client, csrf, invite


def test_health_sets_csrf_cookie(env):
    c = _client()
    assert c.cookies.get("csrf")
    assert c.get("/api/auth/csrf").json()["csrf"] == c.cookies.get("csrf")


def test_post_without_csrf_is_403(env):
    c = _client()
    r = c.post("/api/auth/login", json={"email": "admin@example.com", "password": "x"})
    assert r.status_code == 403
    r = c.post("/api/auth/login", json={"email": "admin@example.com", "password": "x"},
               headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403


def test_admin_bootstrap_and_me(admin: TestClient):
    me = admin.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "admin" and me.json()["email"] == "admin@example.com"


def test_me_unauthenticated(env):
    assert _client().get("/api/auth/me").status_code == 401


def test_signup_needs_valid_invite(admin: TestClient):
    c = _client()
    body = {"email": "a@example.com", "password": "long-password-1", "invite_code": "nope"}
    r = c.post("/api/auth/signup", json=body, headers=csrf(c))
    assert r.status_code == 400 and r.json() == {"detail": "invite_invalid"}
    code = invite(admin, max_uses=1)
    r = c.post("/api/auth/signup", json={**body, "invite_code": code}, headers=csrf(c))
    assert r.status_code == 201
    assert set(r.json()) == {"id", "email", "role"} and r.json()["role"] == "user"
    c2 = _client()
    r = c2.post("/api/auth/signup", json={**body, "email": "b@example.com",
                                          "invite_code": code}, headers=csrf(c2))
    assert r.status_code == 400 and r.json()["detail"] == "invite_invalid"


def test_signup_short_password_and_taken_email(admin: TestClient):
    code = invite(admin, max_uses=3)
    c = _client()
    r = c.post("/api/auth/signup", json={"email": "a@example.com", "password": "short",
                                         "invite_code": code}, headers=csrf(c))
    assert r.status_code == 422
    r = c.post("/api/auth/signup", json={"email": "admin@example.com",
                                         "password": "long-password-1", "invite_code": code},
               headers=csrf(c))
    assert r.status_code == 400 and r.json() == {"detail": "signup_failed"}


def test_login_logout(admin: TestClient):
    assert admin.post("/api/auth/logout", headers=csrf(admin)).status_code == 204
    assert admin.get("/api/auth/me").status_code == 401
    r = admin.post("/api/auth/login", json={"email": "admin@example.com", "password": "bad"},
                   headers=csrf(admin))
    assert r.status_code == 401


def test_session_cookie_is_httponly(env):
    c = _client()
    r = c.post("/api/auth/login", json={"email": "admin@example.com",
                                        "password": "admin-password-1"}, headers=csrf(c))
    cookies = r.headers.get_list("set-cookie")
    session = next(x for x in cookies if x.startswith("session="))
    assert "HttpOnly" in session and "samesite=lax" in session.lower()
    token = next(x for x in cookies if x.startswith("csrf="))
    assert "HttpOnly" not in token


def test_login_rate_limit(env):
    c = _client()
    body = {"email": "admin@example.com", "password": "wrong-password"}
    codes = [c.post("/api/auth/login", json=body, headers=csrf(c)).status_code
             for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    other = c.post("/api/auth/login", json={**body, "email": "x@example.com"},
                   headers=csrf(c))
    assert other.status_code == 401


def test_bad_token_is_401(env):
    c = _client()
    c.cookies.set("session", "not-a-jwt")
    assert c.get("/api/auth/me").status_code == 401


def test_me_401_still_issues_csrf_and_login_works(env):
    from app.main import create_app
    c = TestClient(create_app())
    with c:
        r = c.get("/api/auth/me")
        assert r.status_code == 401 and c.cookies.get("csrf")
        r = c.post("/api/auth/login", json={"email": "admin@example.com",
                                            "password": "admin-password-1"}, headers=csrf(c))
        assert r.status_code == 200
