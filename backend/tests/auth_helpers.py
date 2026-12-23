"""Test sign-in: real accounts and real database sessions, made directly in the test database.

`sign_in()` returns request headers that carry the new session's cookie and CSRF token, so a test can call any route
as that person with `headers=...`, and several people can act in one test with one client. Made-up people only; no
password is set, since these tests are not about logging in (test_accounts.py is)."""
import uuid

import pytest

from backend.app.api import accounts
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import sessions

OLD_KEY = "tf-Qm7xVb2LkR9sWc4HnZ8pYd3GjT6uEa"  # what a test role key used to be: now it must open nothing


def sign_in(role: str = "faculty", name: str | None = None, email: str | None = None,
            roll_no: str | None = None) -> dict:
    """A new active account with this role, signed in. A student is linked to the student record for `roll_no`
    (created if no answer sheet named it yet), as registration from an invitation would."""
    with new_session() as db:
        user = m.User(email=email or f"{role}-{uuid.uuid4().hex[:10]}@example.test", name=name or f"Test {role}",
                      role=role, is_active=True)
        db.add(user)
        db.flush()
        if role == "student":
            roll = roll_no or "R001"
            student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll)).first()
            if student is None:
                student = m.Student(roll_no=roll, name=user.name)
                db.add(student)
            student.user_id = user.id
        token = sessions.create(db, user)
        db.commit()
        return {"Cookie": f"{accounts.cookie_name()}={token}", "X-CSRF-Token": sessions.csrf_token(token),
                "X-Test-User": str(user.id)}


def user_id(headers: dict) -> uuid.UUID:
    return uuid.UUID(headers["X-Test-User"])


def add_member(assessment_id, headers: dict, role: str = "grader", can_publish: bool = False) -> None:
    """Make the account behind `headers` a member of an assessment, as an owner or admin would on the members page."""
    with new_session() as db:
        db.add(m.AssessmentMember(assessment_id=uuid.UUID(str(assessment_id)), user_id=user_id(headers), role=role,
                                  can_publish=can_publish))
        db.commit()


def deactivate(headers: dict) -> None:
    with new_session() as db:
        db.get(m.User, user_id(headers)).is_active = False
        db.commit()


@pytest.fixture()
def owned_assessment(tmp_path, monkeypatch):
    """A throwaway database with one faculty account owning one assessment: (headers, assessment id). For the older
    /materials, /handwritten and /evaluation tests, which need nothing else from the database."""
    from sqlalchemy import create_engine

    from backend.app.db.session import set_engine
    from backend.app.services import materials_service

    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    engine = create_engine(f"sqlite:///{tmp_path / 'owned.db'}", connect_args={"check_same_thread": False})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    headers = sign_in("faculty", name="Dr. Owner")
    with new_session() as db:
        a = materials_service.create_assessment(db, subject_code="BIO", subject_name="Biology", title="Quiz",
                                                actor="Dr. Owner")
        db.flush()
        db.add(m.AssessmentMember(assessment_id=a.id, user_id=user_id(headers), role="owner", can_publish=True))
        db.commit()
        aid = str(a.id)
    yield headers, aid
    engine.dispose()
