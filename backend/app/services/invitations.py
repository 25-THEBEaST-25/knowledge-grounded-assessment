"""Invitations, registration, password resets and account status (accounts PR 2).

Rules that never bend:
- The role, and for a student the roll number, come from the invitation. A registration request carries neither.
- A code is single-use: it is consumed with a compare-and-set update, so two simultaneous registrations with one code
  cannot both succeed. Only the SHA-256 of a code is stored; the code itself is shown once, to whoever created it.
- A roll number belongs to at most one account. Linking is a compare-and-set on students.user_id, backed by a unique
  index, and nothing here ever moves a linked roll number to another account.
- A faculty member may invite a student only for a roll number of an assessment they own, and of none they do not own.
  Checked when the code is made and again when it is used, up to 30 days later. STUDENT_INVITES_BY_FACULTY=false leaves
  inviting students to admins.
- Deactivation ends every session of the account at once, and revokes the open invitations and reset codes it issued."""
import hashlib
import logging
import os
import re
import secrets
import unicodedata
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, passwords, sessions

logger = logging.getLogger(__name__)
INVITE_HOURS_DEFAULT = 72
INVITE_HOURS_MAX = 30 * 24
RESET_HOURS = 24
INVALID_CODE = "This code is not valid. It may be mistyped, used, revoked or expired; ask for a new one."
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Compare-and-set updates: the database alone decides which rows match. SQLAlchemy would otherwise re-evaluate the WHERE
# clause on objects already loaded, where SQLite datetimes have no time zone; the rows are reloaded afterwards.
_DATABASE_DECIDES = {"synchronize_session": False}


class AccountError(ValueError):
    """Refused input: answered 422."""


class NotAllowed(PermissionError):
    """The caller may not do this: answered 403."""


class Conflict(RuntimeError):
    """The request clashes with existing data: answered 409."""


class InvalidCode(ValueError):
    """Unknown, used, revoked, expired or not-for-this-email code: answered 400, always with INVALID_CODE."""


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def clean(value: str | None, field: str, limit: int, required: bool = True) -> str | None:
    """Strip; refuse control characters (a NUL makes PostgreSQL fail) and overlong values."""
    text = unicodedata.normalize("NFC", value or "").strip()
    if not text:
        if required:
            raise AccountError(f"{field} is required.")
        return None
    if any(unicodedata.category(ch) == "Cc" for ch in text):
        raise AccountError(f"{field} contains a control character.")
    if len(text) > limit:
        raise AccountError(f"{field} is too long (at most {limit} characters).")
    return text


def clean_email(value: str | None, required: bool = True) -> str | None:
    email = clean(value, "Email", 320, required)
    if email is None:
        return None
    email = email.lower()
    if not EMAIL.match(email):
        raise AccountError("Email does not look like an email address.")
    return email


def _usable(row, now) -> bool:
    return row.used_at is None and row.revoked_at is None and now < sessions._aware(row.expires_at)


def invite_view(inv: m.Invite) -> dict:
    now = sessions.now()
    state = ("used" if inv.used_at else "revoked" if inv.revoked_at else
             "expired" if now >= sessions._aware(inv.expires_at) else "open")
    return {"id": str(inv.id), "role": inv.role, "roll_no": inv.roll_no, "email": inv.email,
            "assessment_id": str(inv.assessment_id) if inv.assessment_id else None, "state": state,
            "created_by": str(inv.created_by), "created_at": inv.created_at.isoformat(),
            "expires_at": sessions._aware(inv.expires_at).isoformat()}


def _student_for_roll(db: Session, roll_no: str) -> m.Student | None:
    return db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no)).first()


def _owns_assessment_with_roll(db: Session, user: m.User, assessment_id, roll_no: str) -> bool:
    """The faculty account owns this assessment, the roll number is assigned it (roster or submission), and the roll
    number appears in no assessment the account does not own. Otherwise an owner could put any roll number on a
    roster (or upload a sheet for it), redeem the invitation with an email of their choice, and read that student's
    published results in other courses. Such students are invited by an admin."""
    owner = db.query(m.AssessmentMember).filter_by(assessment_id=assessment_id, user_id=user.id, role="owner").first()
    student = _student_for_roll(db, roll_no)
    if not (owner and student):
        return False
    seen = ({r.assessment_id for r in db.query(m.Submission.assessment_id).filter_by(student_id=student.id)}
            | {r.assessment_id for r in db.query(m.AssessmentStudent.assessment_id).filter_by(student_id=student.id)})
    owned = {r.assessment_id for r in db.query(m.AssessmentMember.assessment_id).filter_by(user_id=user.id,
                                                                                           role="owner")}
    return assessment_id in seen and seen <= owned


def faculty_may_invite() -> bool:
    """Off only leaves more work to admins, so anything but a clear "on" (or no setting) counts as off."""
    return os.getenv("STUDENT_INVITES_BY_FACULTY", "true").strip().lower() in {"1", "true", "yes", "on"}


def create_invite(db: Session, creator: m.User, *, role: str, roll_no: str | None = None, email: str | None = None,
                  assessment_id=None, hours: int = INVITE_HOURS_DEFAULT) -> tuple[m.Invite, str]:
    """Returns the invitation and its code. The code is not stored; show it once, to the creator."""
    if role not in ("faculty", "student"):
        raise AccountError("role must be faculty or student.")
    if not 1 <= hours <= INVITE_HOURS_MAX:
        raise AccountError(f"An invitation lasts 1 to {INVITE_HOURS_MAX} hours.")
    email = clean_email(email, required=False)
    if role == "faculty":
        if creator.role != "admin":
            raise NotAllowed("Only an admin can invite faculty.")
        if roll_no or assessment_id:
            raise AccountError("A faculty invitation has no roll number or assessment.")
        roll_no = None
    else:
        roll_no = clean(roll_no, "Roll number", 50)
        if assessment_id is not None and db.get(m.Assessment, assessment_id) is None:
            raise AccountError("Assessment not found.")
        if creator.role != "admin":
            if not faculty_may_invite():
                raise NotAllowed("Only an administrator can invite students here.")
            # Faculty: only for a roll number with a submission in an assessment they own. Same answer whether the
            # assessment, the roll number or the ownership is missing, so this reveals nothing about other courses.
            if assessment_id is None or not _owns_assessment_with_roll(db, creator, assessment_id, roll_no):
                raise NotAllowed("You can invite a student only for a roll number on the roster of an assessment you "
                                 "own, and not in any assessment you do not own. An administrator can invite any "
                                 "student.")
        student = _student_for_roll(db, roll_no)
        if student is not None and student.user_id is not None:
            raise Conflict("This roll number already belongs to an account.")
        now = sessions.now()
        for other in db.query(m.Invite).filter_by(role="student"):
            if other.roll_no and m.roll_key(other.roll_no) == m.roll_key(roll_no) and _usable(other, now):
                raise Conflict("An open invitation for this roll number exists. Revoke it first.")
        if student is not None:
            roll_no = student.roll_no  # the form already on record, so the account shows the same value
    # Only now, after the checks above: otherwise anyone allowed to call this could test which emails have accounts.
    if email and db.query(m.User.id).filter_by(email=email).first():
        raise Conflict("An account with this email already exists.")
    code = secrets.token_urlsafe(32)
    inv = m.Invite(code_hash=code_hash(code), role=role, roll_no=roll_no, email=email, assessment_id=assessment_id,
                   created_by=creator.id, expires_at=sessions.now() + timedelta(hours=hours))
    db.add(inv)
    db.flush()
    audit.log(db, creator, "invite.created", "invite", inv.id,
              {"role": role, "roll_no": roll_no, "email_bound": bool(email),
               "assessment_id": str(assessment_id) if assessment_id else None, "hours": hours})
    return inv, code


def revoke_invite(db: Session, actor: m.User, invite_id) -> m.Invite:
    inv = db.get(m.Invite, invite_id)
    if inv is None or (actor.role != "admin" and inv.created_by != actor.id):
        raise LookupError("Invitation not found.")
    if inv.used_at is not None:
        raise Conflict("This invitation has already been used.")
    if inv.revoked_at is None:
        inv.revoked_at = sessions.now()
        audit.log(db, actor, "invite.revoked", "invite", inv.id, {})
    return inv


def register(db: Session, *, code: str, email: str, name: str, password: str) -> m.User:
    """Create the account an invitation allows. Raises InvalidCode, AccountError, Conflict or PasswordCheckBusy.
    The caller commits; on any error it must roll back."""
    email, name = clean_email(email), clean(name, "Name", 200)
    inv = db.query(m.Invite).filter_by(code_hash=code_hash(code or "")).first() if code and len(code) <= 200 else None
    now = sessions.now()
    if inv is None or not _usable(inv, now) or (inv.email and inv.email != email):
        raise InvalidCode(INVALID_CODE)
    passwords.check_policy(password, email=email, name=name)  # PasswordPolicyError: 422 with the reason
    if db.query(m.User.id).filter_by(email=email).first():
        raise Conflict("An account with this email already exists. Log in instead.")
    password_hash = passwords.hash_password(password)  # before consuming the code: a busy server must not use it up

    consumed = db.execute(update(m.Invite).where(
        m.Invite.id == inv.id, m.Invite.used_at.is_(None), m.Invite.revoked_at.is_(None),
        m.Invite.expires_at > now).values(used_at=now), execution_options=_DATABASE_DECIDES).rowcount
    if consumed != 1:  # someone else used it a moment ago
        raise InvalidCode(INVALID_CODE)
    db.refresh(inv)
    user = m.User(email=email, name=name, role=inv.role, password_hash=password_hash, is_active=True,
                  password_changed_at=now)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise Conflict("An account with this email already exists. Log in instead.")
    inv.used_by = user.id

    if inv.role == "student":
        creator = db.get(m.User, inv.created_by)
        if creator.role != "admin" and not (creator.is_active and faculty_may_invite() and _owns_assessment_with_roll(
                db, creator, inv.assessment_id, inv.roll_no)):
            # Since the code was made, the student came into someone else's assessment, or its maker lost their own.
            logger.warning("Invitation %s refused: its maker may no longer invite this roll number.", inv.id)
            raise InvalidCode(INVALID_CODE)
        student = _student_for_roll(db, inv.roll_no)
        if student is None:
            student = m.Student(roll_no=inv.roll_no, name=name, user_id=user.id)
            db.add(student)
        else:
            linked = db.execute(update(m.Student).where(m.Student.id == student.id, m.Student.user_id.is_(None))
                                .values(user_id=user.id), execution_options=_DATABASE_DECIDES).rowcount
            if linked != 1:
                raise Conflict("This roll number already belongs to an account.")
            db.refresh(student)
        try:
            db.flush()
        except IntegrityError:
            raise Conflict("This roll number already belongs to an account.")
        audit.log(db, user, "student.linked", "student", student.id, {"user_id": str(user.id), "roll_no": inv.roll_no})
    audit.log(db, user, "user.registered", "user", user.id, {"role": inv.role, "invite_id": str(inv.id)})
    return user


def set_active(db: Session, actor: m.User, user_id, active: bool) -> m.User:
    user = db.get(m.User, user_id)
    if user is None:
        raise LookupError("User not found.")
    if not active:
        if user.id == actor.id:
            raise Conflict("You cannot deactivate your own account.")
        if user.role == "admin" and user.is_active and db.query(m.User).filter_by(role="admin", is_active=True).count() <= 1:
            raise Conflict("This is the last active admin.")
    if user.is_active != active:
        user.is_active = active
        payload = {}
        if not active:  # access ends at once, and stays ended if the account is reactivated
            now = sessions.now()
            payload["sessions_ended"] = sessions.revoke_all(db, user.id)
            payload["invites_revoked"] = db.execute(update(m.Invite).where(
                m.Invite.created_by == user.id, m.Invite.used_at.is_(None), m.Invite.revoked_at.is_(None))
                .values(revoked_at=now), execution_options=_DATABASE_DECIDES).rowcount
            payload["reset_codes_revoked"] = db.execute(update(m.PasswordReset).where(
                (m.PasswordReset.user_id == user.id) | (m.PasswordReset.created_by == user.id),
                m.PasswordReset.used_at.is_(None), m.PasswordReset.revoked_at.is_(None))
                .values(revoked_at=now), execution_options=_DATABASE_DECIDES).rowcount
        audit.log(db, actor, "user.activated" if active else "user.deactivated", "user", user.id, payload)
    return user


def create_reset(db: Session, actor: m.User, user_id) -> tuple[m.PasswordReset, str]:
    user = db.get(m.User, user_id)
    if user is None:
        raise LookupError("User not found.")
    if not user.is_active:
        raise Conflict("Activate the account first.")
    now = sessions.now()
    db.execute(update(m.PasswordReset).where(m.PasswordReset.user_id == user.id, m.PasswordReset.used_at.is_(None),
                                             m.PasswordReset.revoked_at.is_(None)).values(revoked_at=now),
               execution_options=_DATABASE_DECIDES)
    code = secrets.token_urlsafe(32)
    reset = m.PasswordReset(user_id=user.id, code_hash=code_hash(code), created_by=actor.id,
                            expires_at=now + timedelta(hours=RESET_HOURS))
    db.add(reset)
    db.flush()
    audit.log(db, actor, "user.reset_code_created", "user", user.id, {"hours": RESET_HOURS})
    return reset, code


def use_reset(db: Session, *, code: str, new_password: str) -> m.User:
    reset = (db.query(m.PasswordReset).filter_by(code_hash=code_hash(code)).first()
             if code and len(code) <= 200 else None)
    now = sessions.now()
    user = db.get(m.User, reset.user_id) if reset else None
    if reset is None or not _usable(reset, now) or user is None or not user.is_active:
        raise InvalidCode(INVALID_CODE)
    passwords.check_policy(new_password, email=user.email, name=user.name)
    password_hash = passwords.hash_password(new_password)
    consumed = db.execute(update(m.PasswordReset).where(
        m.PasswordReset.id == reset.id, m.PasswordReset.used_at.is_(None), m.PasswordReset.revoked_at.is_(None),
        m.PasswordReset.expires_at > now).values(used_at=now), execution_options=_DATABASE_DECIDES).rowcount
    if consumed != 1:
        raise InvalidCode(INVALID_CODE)
    user.password_hash, user.password_changed_at = password_hash, now
    ended = sessions.revoke_all(db, user.id)
    audit.log(db, user, "user.password_reset", "user", user.id, {"sessions_ended": ended})
    return user


def user_view(db: Session, user: m.User) -> dict:
    student = db.scalar(select(m.Student).where(m.Student.user_id == user.id))
    return {"id": str(user.id), "name": user.name, "email": user.email, "role": user.role, "is_active": user.is_active,
            "roll_no": student.roll_no if student else None, "created_at": user.created_at.isoformat(),
            "last_login_at": sessions._aware(user.last_login_at).isoformat() if user.last_login_at else None}
