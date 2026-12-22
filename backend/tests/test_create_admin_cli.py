"""The create-admin command: refuses an unmigrated database, weak passwords and duplicates; never echoes the password."""
import io
import sys

import pytest
import sqlalchemy as sa

from backend.app import cli
from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.tests.account_helpers import PASSWORD, fast_hashing  # noqa: F401
from backend.tests.test_migrations import alembic


@pytest.fixture()
def migrated(tmp_path, monkeypatch, fast_hashing):
    url = f"sqlite:///{tmp_path / 'cli.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    alembic("upgrade", "head")
    engine = sa.create_engine(url, connect_args={"check_same_thread": False})
    set_engine(engine)
    yield url
    engine.dispose()


def run(monkeypatch, capsys, *args, password=PASSWORD):
    monkeypatch.setattr(sys, "stdin", io.StringIO(password + "\n"))
    code = cli.main(["create-admin", "--password-stdin", "--yes", *args])
    out = capsys.readouterr()
    assert password not in out.out + out.err
    return code, out.out + out.err


def users():
    with new_session() as db:
        return db.query(m.User).all()


def test_creates_an_active_admin_with_an_argon2id_hash_and_an_audit_row(migrated, monkeypatch, capsys):
    code, out = run(monkeypatch, capsys, "--email", " Head@Example.TEST ", "--name", "Head of Department")
    assert code == 0 and "Admin account created for head@example.test" in out
    (u,) = users()
    assert (u.email, u.role, u.is_active) == ("head@example.test", "admin", True)
    assert u.password_hash.startswith("$argon2id$") and u.password_changed_at is not None
    with new_session() as db:
        (row,) = db.query(m.AuditLog).all()
    assert (row.action, row.entity_id, row.actor) == ("user.admin_created", str(u.id), "command line")


def test_refuses_a_weak_password(migrated, monkeypatch, capsys):
    code, out = run(monkeypatch, capsys, "--email", "a@example.test", "--name", "A", password="short")
    assert code == 1 and "at least 15" in out and users() == []


def test_refuses_an_existing_email(migrated, monkeypatch, capsys):
    assert run(monkeypatch, capsys, "--email", "a@example.test", "--name", "A")[0] == 0
    code, out = run(monkeypatch, capsys, "--email", "A@example.test", "--name", "B")
    assert code == 1 and "already exists" in out and len(users()) == 1


def test_refuses_a_database_that_is_not_migrated(tmp_path, monkeypatch, capsys, fast_hashing):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    alembic("upgrade", "0002")
    engine = sa.create_engine(url)
    set_engine(engine)
    code, out = run(monkeypatch, capsys, "--email", "a@example.test", "--name", "A")
    assert code == 1 and f"revision 0002, not {cli._head_revision()}" in out and "Nothing was changed" in out
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM users")).scalar() == 0
    engine.dispose()


def test_asks_before_writing_unless_told_not_to(migrated, monkeypatch, capsys):
    answers = iter(["n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(sys, "stdin", io.StringIO(PASSWORD + "\n"))
    assert cli.main(["create-admin", "--password-stdin", "--email", "a@example.test", "--name", "A"]) == 1
    assert users() == []


def test_the_password_is_never_an_argument():
    with pytest.raises(SystemExit):
        cli.main(["create-admin", "--email", "a@example.test", "--name", "A", "--password", PASSWORD])


# ---------- invite ----------
def _admin(monkeypatch, capsys):
    assert run(monkeypatch, capsys, "--email", "head@example.test", "--name", "Head of Department")[0] == 0


def test_invite_prints_a_code_once_for_an_active_admin(migrated, monkeypatch, capsys):
    _admin(monkeypatch, capsys)
    assert cli.main(["invite", "--by", "HEAD@example.test", "--role", "faculty", "--email", "prof@example.test"]) == 0
    out = capsys.readouterr().out
    code = out.split("Code (shown once): ")[1].strip()
    from backend.app.services import invitations
    with new_session() as db:
        (inv,) = db.query(m.Invite).all()
    assert inv.code_hash == invitations.code_hash(code) and inv.role == "faculty" and inv.email == "prof@example.test"


def test_invite_refuses_someone_who_is_not_an_active_admin(migrated, monkeypatch, capsys):
    _admin(monkeypatch, capsys)
    assert cli.main(["invite", "--by", "nobody@example.test", "--role", "faculty"]) == 1
    assert cli.main(["invite", "--by", "head@example.test", "--role", "student"]) == 1  # no roll number
    assert "Nothing was changed" in capsys.readouterr().err
    with new_session() as db:
        assert db.query(m.Invite).count() == 0
