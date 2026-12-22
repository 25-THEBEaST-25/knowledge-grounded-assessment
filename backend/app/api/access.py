"""Who is calling, and what they may do with one assessment.

Two kinds of caller, until the role keys are removed (accounts PR 5):
- KEY: the shared faculty or student key (api/auth.py). It keeps exactly the access it always had: every assessment.
  That is the documented, temporary exception, and it is the reason PR 5 exists.
- ACCOUNT: a session cookie. Access comes only from rows in assessment_members, which the server writes; nothing the
  client sends (an assessment id in a form, a reviewer name, a role) grants anything.

A request with an Authorization header is a key request, even with a cookie: a key is never combined with a session.

Permissions on one assessment:

    action    owner   grader              (admin, unrelated faculty, students)
    VIEW      yes     yes                 no
    GRADE     yes     yes                 no
    PUBLISH   yes     with can_publish    no
    MANAGE    yes     no                  no

Someone with no membership gets 404, as if the assessment did not exist, so ids cannot be tested. A member without the
permission gets 403. Admins manage accounts and memberships but are not members, so they see no answer sheet or mark.
"""
import uuid
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from backend.app.api import accounts, auth
from backend.app.db import models as m
from backend.app.db.session import get_db
from backend.app.services.audit import Actor

KEY, ACCOUNT = "key", "account"
VIEW, GRADE, PUBLISH, MANAGE = "view", "grade", "publish", "manage"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
NOT_FOUND = "Assessment not found"


@dataclass(frozen=True)
class Caller:
    kind: str  # KEY | ACCOUNT
    role: str  # faculty | student | admin
    actor: Actor  # the name recorded in audit rows and reviews, with the account id for ACCOUNT callers
    user: m.User | None = None
    roll_no: str | None = None  # student key only: the X-Student-Roll header

    @property
    def is_key(self) -> bool:
        return self.kind == KEY


def _session(request: Request, db: Session, roles: tuple[str, ...]) -> m.User:
    cur = accounts.current(request, db)
    if request.method not in SAFE_METHODS:
        accounts.current_for_change(request, cur)  # CSRF token and Origin
    if cur.user.role not in roles:
        raise HTTPException(403, "Your account cannot do this.")
    return cur.user


def staff(request: Request, authorization: str | None = Header(default=None),
          x_reviewer: str = Header(default="faculty"), db: Session = Depends(get_db)) -> Caller:
    """The faculty key, or a faculty or admin session."""
    if authorization is not None:
        who = auth.faculty(request, authorization, x_reviewer)
        return Caller(KEY, "faculty", Actor(who.name))
    user = _session(request, db, ("faculty", "admin"))
    return Caller(ACCOUNT, user.role, Actor(user.name, user.id), user=user)


def faculty(caller: Caller = Depends(staff)) -> Caller:
    """The faculty key, or a faculty session: not an admin."""
    if caller.role != "faculty":
        raise HTTPException(403, "Only faculty accounts can do this.")
    return caller


def account_staff(caller: Caller = Depends(staff)) -> Caller:
    """A faculty or admin session, never the shared key: for granting access to accounts, which a key cannot do."""
    if caller.is_key:
        raise HTTPException(403, "Use an admin or owner account for this, not the shared key.")
    return caller


def student(request: Request, authorization: str | None = Header(default=None),
            x_student_roll: str = Header(default=""), db: Session = Depends(get_db)) -> Caller:
    """The student key with X-Student-Roll, or a student session."""
    if authorization is not None:
        who = auth.student(request, authorization, x_student_roll)
        return Caller(KEY, "student", Actor(who.name), roll_no=who.name)
    user = _session(request, db, ("student",))
    return Caller(ACCOUNT, "student", Actor(user.name, user.id), user=user)


def membership(db: Session, caller: Caller, assessment_id) -> m.AssessmentMember | None:
    if caller.is_key or caller.user is None or caller.role != "faculty":
        return None
    return db.query(m.AssessmentMember).filter_by(assessment_id=assessment_id, user_id=caller.user.id).first()


def allows(member: m.AssessmentMember | None, action: str) -> bool:
    if member is None:
        return False
    if member.role == "owner":
        return True
    return member.role == "grader" and (action in (VIEW, GRADE) or (action == PUBLISH and member.can_publish))


def check(db: Session, caller: Caller, assessment: m.Assessment, action: str) -> None:
    """Raise unless the caller may do `action` on this assessment."""
    if caller.is_key and caller.role == "faculty":
        return  # the shared faculty key: unchanged until it is removed
    member = membership(db, caller, assessment.id)
    if member is None:
        raise HTTPException(404, NOT_FOUND)
    if not allows(member, action):
        raise HTTPException(403, "Your role on this assessment does not allow this.")


def assessment(db: Session, caller: Caller, assessment_id, action: str) -> m.Assessment:
    """The assessment with this id if the caller may do `action` on it. Accepts any string: a malformed id is 404."""
    try:
        aid = uuid.UUID(str(assessment_id))
    except ValueError:
        raise HTTPException(404, NOT_FOUND)
    a = db.get(m.Assessment, aid)
    if a is None:
        raise HTTPException(404, NOT_FOUND)
    check(db, caller, a, action)
    return a


def legacy_scope(db: Session, caller: Caller, assessment_id: str | None, action: str) -> str | None:
    """The older /materials, /evaluation and /handwritten routes name an assessment as free text. A key caller keeps
    that. An account must name a real assessment it may do `action` on; the id is returned in canonical form."""
    if caller.is_key:
        return assessment_id
    if not assessment_id:
        raise HTTPException(422, "assessment_id is required: the id of an assessment you are a member of.")
    return str(assessment(db, caller, assessment_id, action).id)
