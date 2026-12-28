"""Who is calling, and what they may do with one assessment.

Every protected route needs an individual account's session (the cookie from /auth/login); writes also need its CSRF
token and an allowed Origin. There is no other way in: the shared role keys were removed, and a request that sends only
an Authorization header is refused with 401. Access to an assessment comes only from rows in assessment_members, which
the server writes; nothing the client sends (an assessment id in a form, a reviewer name, a roll number, a role)
grants anything.

Permissions on one assessment:

    action    owner   grader              (admin, unrelated faculty, students)
    VIEW      yes     yes                 no
    GRADE     yes     yes                 no
    PUBLISH   yes     with can_publish    no
    MANAGE    yes     no                  no       (unpublishing a result included)

Someone with no membership gets 404, as if the assessment did not exist, so ids cannot be tested. A member without the
permission gets 403. Admins manage accounts and memberships but are not members, so they see no answer sheet or mark.
"""
import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.app.api import accounts
from backend.app.db import models as m
from backend.app.db.session import get_db
from backend.app.services.audit import Actor

VIEW, GRADE, PUBLISH, MANAGE = "view", "grade", "publish", "manage"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
NOT_FOUND = "Assessment not found"
KEYS_REMOVED = "Shared API keys are no longer accepted. Sign in with your own account."


@dataclass(frozen=True)
class Caller:
    role: str  # faculty | student | admin
    actor: Actor  # the name recorded in audit rows and reviews, with the account id
    user: m.User


def _session(request: Request, db: Session, roles: tuple[str, ...]) -> m.User:
    try:
        cur = accounts.current(request, db)
    except HTTPException as exc:
        if exc.status_code == 401 and request.headers.get("authorization"):
            raise HTTPException(401, KEYS_REMOVED) from None  # say why, instead of a bare "not signed in"
        raise
    if request.method not in SAFE_METHODS:
        accounts.current_for_change(request, cur)  # CSRF token and Origin
    if cur.user.role not in roles:
        raise HTTPException(403, "Your account cannot do this.")
    return cur.user


def _caller(user: m.User) -> Caller:
    return Caller(user.role, Actor(user.name, user.id), user)


def staff(request: Request, db: Session = Depends(get_db)) -> Caller:
    """A faculty or admin session."""
    return _caller(_session(request, db, ("faculty", "admin")))


def faculty(caller: Caller = Depends(staff)) -> Caller:
    """A faculty session: not an admin."""
    if caller.role != "faculty":
        raise HTTPException(403, "Only faculty accounts can do this.")
    return caller


def student(request: Request, db: Session = Depends(get_db)) -> Caller:
    """A student session."""
    return _caller(_session(request, db, ("student",)))


def membership(db: Session, caller: Caller, assessment_id) -> m.AssessmentMember | None:
    if caller.role != "faculty":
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


def named_assessment(db: Session, caller: Caller, assessment_id: str | None, action: str) -> str:
    """The older /materials, /evaluation and /handwritten routes take the assessment id as a form or body field. It must
    name a real assessment the account may do `action` on; the id is returned in canonical form."""
    if not assessment_id:
        raise HTTPException(422, "assessment_id is required: the id of an assessment you are a member of.")
    return str(assessment(db, caller, assessment_id, action).id)
