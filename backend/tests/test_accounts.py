"""Login, logout, sessions, CSRF and password changes (accounts PR 1). Runs on SQLite, and on PostgreSQL when
SNAPTIX_TEST_POSTGRES_URL is set."""
import hashlib
import logging
from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.api import accounts, login_throttle
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import passwords, sessions
from backend.tests.account_helpers import (  # noqa: F401  (fixtures)
    ORIGIN, OTHER_PASSWORD, PASSWORD, client, csrf, db_engine, fast_hashing, login, make_user, session_rows,
    shift_session,
)
from backend.tests.auth_helpers import FACULTY_HEADERS

COOKIE = "snaptix_session"


# ---------- login ----------
def test_login_sets_an_httponly_lax_session_cookie_and_returns_the_user(client):
    uid = make_user()
    r = login(client)
    assert r.status_code == 200
    body = r.json()
    assert body["user"] == {"id": str(uid), "name": "Ada Example", "email": "ada@example.test", "role": "faculty",
                            "roll_no": None}
    assert len(body["csrf_token"]) == 64
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    for attribute in ("HttpOnly", "Path=/", "SameSite=lax", "Max-Age=43200"):
        assert attribute in cookie
    assert "Domain" not in cookie


def test_secure_cookie_uses_the_host_prefix_by_default(db_engine, fast_hashing, monkeypatch):
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    make_user()
    c = TestClient(app, base_url="https://testserver")
    r = login(c)
    assert r.status_code == 200
    assert r.headers["set-cookie"].startswith("__Host-snaptix_session=")
    assert "Secure" in r.headers["set-cookie"]
    assert c.get("/auth/me").status_code == 200


def test_the_database_keeps_only_a_hash_of_the_session_token(client):
    make_user()
    login(client)
    token = client.cookies[COOKIE]
    (row,) = session_rows()
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr([getattr(row, c.name) for c in m.UserSession.__table__.columns])


def test_email_is_matched_without_regard_to_case_or_spaces(client):
    make_user()
    assert login(client, email="  ADA@Example.TEST ").status_code == 200


def test_every_failed_login_gets_the_same_answer(client):
    make_user()
    make_user(email="nopass@example.test", password=None)
    make_user(email="gone@example.test", active=False)
    answers = [login(client, email=e, password=p) for e, p in [
        ("ada@example.test", OTHER_PASSWORD), ("nobody@example.test", PASSWORD),
        ("nopass@example.test", PASSWORD), ("gone@example.test", PASSWORD)]]
    assert {(r.status_code, r.json()["detail"]) for r in answers} == {(401, accounts.WRONG_LOGIN)}
    assert all("set-cookie" not in r.headers for r in answers)
    assert session_rows() == []


def test_an_unknown_email_still_costs_one_full_password_check(client, monkeypatch):
    seen = []
    real = passwords.verify
    monkeypatch.setattr(passwords, "verify", lambda h, p: seen.append(h) or real(h, p))
    login(client, email="nobody@example.test")
    assert seen == [None]  # verify(None, ...) checks against the dummy hash


def test_logging_in_again_ends_the_previous_session(client):
    make_user()
    login(client)
    first = client.cookies[COOKIE]
    login(client)
    assert client.cookies[COOKIE] != first
    old = TestClient(app, cookies={COOKIE: first})
    assert old.get("/auth/me").status_code == 401


def test_login_records_the_time_and_an_audit_row_without_secrets(client):
    uid = make_user()
    login(client)
    token = client.cookies[COOKIE]
    with new_session() as db:
        assert db.get(m.User, uid).last_login_at is not None
        rows = db.query(m.AuditLog).all()
    assert [(r.action, r.entity, r.entity_id) for r in rows] == [("auth.login", "user", str(uid))]
    assert PASSWORD not in repr(rows[0].payload) and token not in repr(rows[0].payload)


def test_neither_password_nor_token_reaches_the_log(client, caplog):
    make_user()
    with caplog.at_level(logging.DEBUG):
        login(client, password=OTHER_PASSWORD)
        login(client)
    assert OTHER_PASSWORD not in caplog.text and PASSWORD not in caplog.text
    assert client.cookies[COOKIE] not in caplog.text


# ---------- sessions ----------
def test_me_needs_a_session_and_never_shows_the_password_hash(client):
    assert client.get("/auth/me").status_code == 401
    make_user()
    login(client)
    r = client.get("/auth/me")
    assert r.status_code == 200
    assert "password" not in r.text and "argon2" not in r.text


def test_a_tampered_or_oversized_cookie_is_refused(client):
    make_user()
    login(client)
    token = client.cookies[COOKIE]
    for value in (token[:-1] + ("A" if token[-1] != "A" else "B"), "x" * 500, ""):
        assert TestClient(app, cookies={COOKIE: value}).get("/auth/me").status_code == 401


def test_session_ends_after_two_idle_hours(client):
    make_user()
    login(client)
    shift_session(last_seen_at=-(sessions.IDLE - timedelta(minutes=1)))
    assert client.get("/auth/me").status_code == 200  # activity: last_seen_at moves forward
    shift_session(last_seen_at=-(sessions.IDLE + timedelta(seconds=1)))
    assert client.get("/auth/me").status_code == 401


def test_session_ends_after_twelve_hours_whatever_the_activity(client):
    make_user()
    login(client)
    shift_session(expires_at=-timedelta(seconds=1))
    assert client.get("/auth/me").status_code == 401


def test_activity_is_written_at_most_once_a_minute(client):
    make_user()
    login(client)
    (before,) = session_rows()
    client.get("/auth/me")
    (after,) = session_rows()
    assert after.last_seen_at == before.last_seen_at
    shift_session(last_seen_at=-timedelta(minutes=2))
    client.get("/auth/me")
    (later,) = session_rows()
    assert sessions._aware(later.last_seen_at) > sessions.now() - timedelta(minutes=1)


def test_deactivating_a_user_ends_their_sessions_at_once(client):
    uid = make_user()
    login(client)
    with new_session() as db:
        db.get(m.User, uid).is_active = False
        db.commit()
    assert client.get("/auth/me").status_code == 401


# ---------- logout and CSRF ----------
def test_logout_needs_the_csrf_token(client):
    make_user()
    login(client)
    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"X-CSRF-Token": "0" * 64}).status_code == 403
    assert client.get("/auth/me").status_code == 200


def test_logout_revokes_the_session_on_the_server(client):
    make_user()
    login(client)
    token = client.cookies[COOKIE]
    r = client.post("/auth/logout", headers=csrf(client))
    assert r.status_code == 200
    assert f'{COOKIE}=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]
    replay = TestClient(app, cookies={COOKIE: token})  # a copied cookie is worthless after logout
    assert replay.get("/auth/me").status_code == 401
    (row,) = session_rows()
    assert row.revoked_at is not None


def test_one_sessions_csrf_token_does_not_work_for_another(client):
    make_user()
    other = TestClient(app)
    login(other)
    stolen = csrf(other)
    login(client)
    assert client.post("/auth/logout", headers=stolen).status_code == 403


def test_requests_from_another_site_are_refused(client):
    make_user()
    assert login(client, headers={"Origin": "https://evil.example"}).status_code == 403
    assert login(client, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert login(client, headers={"Origin": ORIGIN}).status_code == 200
    token = csrf(client)
    assert client.post("/auth/logout", headers={**token, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/auth/logout", headers={**token, "Origin": ORIGIN}).status_code == 200


# ---------- password change ----------
def _change(c, current=PASSWORD, new=OTHER_PASSWORD, headers=None):
    return c.post("/auth/password", json={"current_password": current, "new_password": new},
                  headers=csrf(c) if headers is None else headers)


def test_password_change_needs_a_session_and_the_csrf_token(client):
    assert client.post("/auth/password", json={"current_password": "a", "new_password": "b"}).status_code == 401
    make_user()
    login(client)
    assert _change(client, headers={}).status_code == 403


def test_password_change_checks_the_current_password_and_the_rules(client):
    make_user()
    login(client)
    assert _change(client, current=OTHER_PASSWORD).status_code == 403
    assert _change(client, new=PASSWORD).status_code == 422
    assert _change(client, new="short").status_code == 422
    assert _change(client, new="ada example is my password").status_code == 422
    assert login(TestClient(app)).status_code == 200  # nothing changed


def test_password_change_ends_the_other_sessions_and_keeps_this_one(client):
    uid = make_user()
    other = TestClient(app)
    login(other)
    login(client)
    r = _change(client)
    assert r.status_code == 200 and r.json()["other_sessions_ended"] == 1
    assert other.get("/auth/me").status_code == 401
    assert client.get("/auth/me").status_code == 200
    assert login(TestClient(app)).status_code == 401
    assert login(TestClient(app), password=OTHER_PASSWORD).status_code == 200
    with new_session() as db:
        u = db.get(m.User, uid)
        assert u.password_changed_at is not None and u.password_hash.startswith("$argon2id$")
        actions = [a.action for a in db.query(m.AuditLog).order_by(m.AuditLog.created_at)]
    assert "auth.password_changed" in actions


# ---------- guessing limits ----------
def test_too_many_wrong_passwords_from_one_address_are_refused_for_a_while(client):
    make_user()
    for _ in range(login_throttle.ADDRESS_FAILURES):
        assert login(client, email=f"guess{_}@example.test").status_code == 401
    r = login(client)  # even the right password: the answer must not reveal it
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_wrong_current_passwords_count_towards_the_limit(client):
    make_user()
    login(client)
    for _ in range(login_throttle.ACCOUNT_FAILURES):
        assert _change(client, current=OTHER_PASSWORD).status_code == 403
    assert _change(client).status_code == 429


# ---------- the session opens nothing else yet ----------
def test_a_session_does_not_open_any_role_key_endpoint(client):
    make_user(role="admin")
    login(client)
    assert client.get("/assessments").status_code == 401
    assert client.get("/students/me/results").status_code == 401
    assert client.post("/assessments", json={"subject_code": "X", "subject_name": "X", "title": "X"},
                       headers=csrf(client)).status_code == 401
    assert client.get("/assessments", headers=FACULTY_HEADERS).status_code == 200  # the keys still work


def test_accounts_work_while_the_role_keys_are_refused(client, monkeypatch):
    monkeypatch.delenv("FACULTY_API_KEY")
    make_user()
    assert login(client).status_code == 200
    assert client.get("/assessments").status_code == 503


def test_login_bodies_are_limited_before_they_are_read(client):
    r = client.post("/auth/login", content=b'{"email":"' + b"a" * 9000 + b'","password":"x"}',
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_writes_outside_auth_still_need_the_faculty_key_before_the_body(client):
    make_user()
    login(client)
    r = client.post("/assessments/x/documents", content=b"x" * 1000, headers=csrf(client))
    assert r.status_code == 401
