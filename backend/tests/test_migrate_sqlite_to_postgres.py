"""The SQLite->PostgreSQL data migrator copies every row and value into an empty, head-revision PostgreSQL database,
refuses a non-empty or wrong target, and writes nothing on a dry run.

Runs only when SNAPTIX_TEST_POSTGRES_URL points at a scratch PostgreSQL database; each test uses its own schema and
drops it afterwards, so it never touches anything else in that database."""
import io
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from backend.app.db import models as m
from backend.scripts import migrate_sqlite_to_postgres as mig
from backend.tests.account_helpers import PG_URL

pytestmark = pytest.mark.skipif(not PG_URL, reason="set SNAPTIX_TEST_POSTGRES_URL to a scratch database")

NOW = datetime(2026, 12, 31, 9, 30, tzinfo=timezone.utc)
U1, U2 = uuid.uuid4(), uuid.uuid4()
A1, A2, A3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

# Two users and three audit rows cover a UUID primary key, String, Boolean, a nullable timezone-aware DateTime,
# a JSON/JSONB payload, a nullable foreign key (A2 has none), and a parent-before-child copy order.
USERS = [
    {"id": U1, "created_at": NOW, "name": "Prof One", "email": "one@c.edu", "role": "faculty",
     "password_hash": "argon2-x", "is_active": True, "password_changed_at": NOW, "last_login_at": None},
    {"id": U2, "created_at": NOW, "name": "Stu Two", "email": "two@c.edu", "role": "student",
     "password_hash": None, "is_active": False, "password_changed_at": None, "last_login_at": None},
]
AUDIT = [
    {"id": A1, "created_at": NOW, "actor": "Prof One", "actor_user_id": U1, "action": "create",
     "entity": "assessment", "entity_id": "e1", "payload": {"marks": [1, 2, 3], "nested": {"ok": True}}},
    {"id": A2, "created_at": NOW, "actor": "System", "actor_user_id": None, "action": "seed",
     "entity": "system", "entity_id": "e2", "payload": {}},
    {"id": A3, "created_at": NOW, "actor": "Stu Two", "actor_user_id": U2, "action": "login",
     "entity": "session", "entity_id": "e3", "payload": {"ip": "203.0.113.4"}},
]


def _upgrade_head(url, monkeypatch):
    monkeypatch.setenv("SNAPTIX_SKIP_DOTENV", "1")
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(mig.__file__).resolve().parents[2] / "backend" / "alembic"))
    command.upgrade(cfg, "head")


@pytest.fixture()
def source_url(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'source.db'}"
    _upgrade_head(url, monkeypatch)
    engine = sa.create_engine(url)
    with engine.begin() as c:
        c.execute(m.User.__table__.insert(), USERS)
        c.execute(m.AuditLog.__table__.insert(), AUDIT)
    engine.dispose()
    return url


@pytest.fixture()
def target_url(monkeypatch):
    schema = f"mig_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as c:
        c.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}"
    _upgrade_head(url, monkeypatch)
    try:
        yield url
    finally:
        with admin.begin() as c:
            c.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _count(url, table):
    engine = sa.create_engine(url)
    try:
        with engine.connect() as c:
            return c.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
    finally:
        engine.dispose()


def test_dry_run_reports_the_plan_and_writes_nothing(source_url, target_url):
    out = io.StringIO()
    rc = mig.run(source_url, target_url, write=False, batch_size=1000, out=out)
    assert rc == 0
    text = out.getvalue()
    assert "users: 2" in text and "audit_logs: 3" in text and "Dry run" in text
    assert _count(target_url, m.User.__table__) == 0 and _count(target_url, m.AuditLog.__table__) == 0


def test_copy_moves_every_row_and_value(source_url, target_url):
    out = io.StringIO()
    rc = mig.run(source_url, target_url, write=True, batch_size=2, out=out)  # batch 2 forces several batches
    assert rc == 0 and "Copied 5 rows" in out.getvalue()
    engine = sa.create_engine(target_url)
    try:
        with engine.connect() as c:
            assert c.execute(sa.select(sa.func.count()).select_from(m.User.__table__)).scalar_one() == 2
            assert c.execute(sa.select(sa.func.count()).select_from(m.AuditLog.__table__)).scalar_one() == 3

            u1 = c.execute(sa.select(m.User.__table__).where(m.User.__table__.c.id == U1)).mappings().one()
            assert u1["name"] == "Prof One" and u1["role"] == "faculty" and u1["email"] == "one@c.edu"
            assert u1["is_active"] is True and u1["last_login_at"] is None and u1["password_changed_at"] is not None
            assert u1["created_at"] == NOW

            u2 = c.execute(sa.select(m.User.__table__).where(m.User.__table__.c.id == U2)).mappings().one()
            assert u2["is_active"] is False and u2["password_hash"] is None

            a1 = c.execute(sa.select(m.AuditLog.__table__).where(m.AuditLog.__table__.c.id == A1)).mappings().one()
            assert a1["payload"] == {"marks": [1, 2, 3], "nested": {"ok": True}} and a1["actor_user_id"] == U1
            a2 = c.execute(sa.select(m.AuditLog.__table__).where(m.AuditLog.__table__.c.id == A2)).mappings().one()
            assert a2["actor_user_id"] is None and a2["payload"] == {}
    finally:
        engine.dispose()


def test_refuses_a_non_empty_target(source_url, target_url):
    assert mig.run(source_url, target_url, write=True, batch_size=1000, out=io.StringIO()) == 0
    out = io.StringIO()
    rc = mig.run(source_url, target_url, write=True, batch_size=1000, out=out)  # target now looks live
    assert rc == 2 and "not empty" in out.getvalue()
    # the refused run changed nothing: still exactly the first copy's rows
    assert _count(target_url, m.User.__table__) == 2 and _count(target_url, m.AuditLog.__table__) == 3


def test_refuses_when_the_source_is_not_sqlite(target_url):
    out = io.StringIO()
    rc = mig.run(target_url, target_url, write=True, batch_size=1000, out=out)
    assert rc == 2 and "must be a SQLite" in out.getvalue()


def test_refuses_a_target_that_is_not_at_head(source_url, monkeypatch):
    schema = f"mig_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as c:
        c.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}"
    try:
        monkeypatch.setenv("SNAPTIX_SKIP_DOTENV", "1")
        monkeypatch.setenv("DATABASE_URL", url)
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(mig.__file__).resolve().parents[2] / "backend" / "alembic"))
        command.upgrade(cfg, "0002")  # an older revision, not head
        out = io.StringIO()
        rc = mig.run(source_url, url, write=True, batch_size=1000, out=out)
        assert rc == 2 and "not head" in out.getvalue()
    finally:
        with admin.begin() as c:
            c.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
