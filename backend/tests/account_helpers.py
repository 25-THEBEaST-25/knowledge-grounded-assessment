"""Shared setup for the account tests. Made-up people and passwords only."""
import os
import uuid

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.app.main import app
from backend.app.services import passwords, sessions
from backend.tests.auth_helpers import FACULTY_KEY, STUDENT_KEY

PG_URL = os.getenv("SNAPTIX_TEST_POSTGRES_URL")
PASSWORD = "plum kettle orbit lantern 47"
OTHER_PASSWORD = "quiet harbor velvet compass 19"
ORIGIN = "http://localhost:3000"

BACKENDS = [pytest.param("sqlite", id="sqlite"),
            pytest.param("postgres", id="postgres",
                         marks=pytest.mark.skipif(not PG_URL, reason="set SNAPTIX_TEST_POSTGRES_URL to a scratch database"))]


@pytest.fixture()
def fast_hashing(monkeypatch):
    """Argon2id with the smallest cost: the tests check behaviour, test_passwords checks the real parameters."""
    monkeypatch.setattr(passwords, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture(params=BACKENDS)
def db_engine(request, tmp_path, monkeypatch):
    monkeypatch.setenv("FACULTY_API_KEY", FACULTY_KEY)
    monkeypatch.setenv("STUDENT_API_KEY", STUDENT_KEY)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("CORS_ORIGINS", ORIGIN)
    if request.param == "sqlite":
        engine = create_engine(f"sqlite:///{tmp_path / 'accounts.db'}", connect_args={"check_same_thread": False})
        set_engine(engine)
        m.Base.metadata.create_all(engine)
        yield engine
        engine.dispose()
        return
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(PG_URL)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}"})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture()
def client(db_engine, fast_hashing, monkeypatch):
    """Plain-HTTP client: the cookie is set without Secure so the test client sends it back."""
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    return TestClient(app)


def make_user(email="ada@example.test", name="Ada Example", role="faculty", password=PASSWORD, active=True):
    with new_session() as db:
        u = m.User(email=email, name=name, role=role, is_active=active,
                   password_hash=passwords.hash_password(password) if password else None)
        db.add(u)
        db.commit()
        return u.id


def login(c: TestClient, email="ada@example.test", password=PASSWORD, **kw):
    return c.post("/auth/login", json={"email": email, "password": password}, **kw)


def csrf(c: TestClient) -> dict:
    return {"X-CSRF-Token": c.get("/auth/me").json()["csrf_token"]}


def session_rows():
    with new_session() as db:
        return db.query(m.UserSession).all()


def shift_session(**changes):
    """Move the only session's timestamps, e.g. last_seen_at=-2h, to test expiry without waiting."""
    with new_session() as db:
        s = db.query(m.UserSession).one()
        for field, delta in changes.items():
            setattr(s, field, sessions.now() + delta)
        db.commit()
