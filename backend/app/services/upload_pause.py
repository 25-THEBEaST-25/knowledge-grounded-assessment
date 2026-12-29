"""Student uploads that stop working through no fault of the students, and the time that is given back.

Two things interrupt open uploads: approved marking material changes, which withdraws the approval, and the owner hides
questions that students were answering. `Assessment.uploads_interrupted_at` is the moment the first of them happened. The
interruption ends when uploads work again: the materials are approved, hidden questions are shown again, and the owner has
uploads switched on. Then, in the same transaction, the deadline moves (`credited`), students are told and the audit log
gets both deadlines. Nothing here switches uploads on or off, and no answer sheet is touched.

Every caller holds the assessment row (content_lock.hold), so a sheet is either received before an interruption or
refused with the reason, and two approvals at once give the time back once."""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit
from backend.app.services import student_notices as notices

APPROVED = "MATERIALS_APPROVED"
MINIMUM = timedelta(minutes=60)


def now() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)  # SQLite returns naive values


def _iso(value: datetime | None) -> str | None:
    return aware(value).isoformat() if value else None


def state(a: m.Assessment, at: datetime | None = None) -> str:
    """open | closed | paused (interrupted, see above) | deadline_passed | not_ready (materials never approved, or changed
    while uploads were not open)."""
    if not a.student_uploads_open:
        return "closed"
    interrupted = a.uploads_interrupted_at is not None
    if a.status != APPROVED:
        return "paused" if interrupted else "not_ready"
    close = aware(a.uploads_close_at)
    if close is not None and (at or now()) >= close:
        return "paused" if interrupted else "deadline_passed"  # it will move once hidden questions are shown again
    return "open"


def before_material_change(db: Session, a: m.Assessment, actor) -> None:
    """Called before new material withdraws the approval. Students are told once: further changes find it withdrawn."""
    if a.status != APPROVED or not a.student_uploads_open:
        return
    if a.uploads_interrupted_at is None:
        if state(a) != "open":
            return
        a.uploads_interrupted_at = now()
    told = notices.tell(db, a.id, notices.UPLOADS_PAUSED, details={"deadline": _iso(a.uploads_close_at)})
    audit.log(db, actor, "assessment.uploads_paused", "assessment", a.id,
              {"since": _iso(a.uploads_interrupted_at), "deadline": _iso(a.uploads_close_at), "students_told": told})


def questions_hidden(a: m.Assessment, *, uploads_worked: bool) -> bool:
    """Students were answering questions they can no longer read. Returns whether time will be given back."""
    if a.uploads_interrupted_at is None and not uploads_worked:
        return False
    a.uploads_interrupted_at = a.uploads_interrupted_at or now()
    a.interrupted_by_hiding = True
    return True


def deadline_set_by_owner(a: m.Assessment) -> None:
    """The owner chose a new deadline during an interruption: only the time after that counts as lost."""
    if a.uploads_interrupted_at is not None:
        a.uploads_interrupted_at = now()


def resume_if_over(db: Session, a: m.Assessment, actor, *, deadline_just_set: bool = False) -> None:
    """Called after each change that can end an interruption: an approval, and the owner's settings."""
    if a.uploads_interrupted_at is None:
        return
    if a.interrupted_by_hiding and a.questions_visible:
        a.interrupted_by_hiding = False
    if a.status != APPROVED or a.interrupted_by_hiding or not a.student_uploads_open:
        return
    since, before = aware(a.uploads_interrupted_at), aware(a.uploads_close_at)
    if before is not None and not deadline_just_set:
        a.uploads_close_at = credited(before, since, now())
    a.uploads_interrupted_at = None
    moved = aware(a.uploads_close_at) != before
    told = 0
    if state(a) == "open":  # not if the owner set a deadline that has passed
        told = notices.tell(db, a.id, notices.UPLOADS_RESUMED, details={"deadline": _iso(a.uploads_close_at), "moved": moved})
    audit.log(db, actor, "assessment.uploads_resumed", "assessment", a.id,
              {"since": _iso(since), "deadline": {"from": _iso(before), "to": _iso(a.uploads_close_at)}, "students_told": told})


def credited(deadline: datetime, since: datetime, until: datetime) -> datetime:
    """The deadline after an interruption: later by all the time lost and by at least MINIMUM, with at least MINIMUM left
    from now, in whole minutes, rounded up. A deadline that had passed before the interruption stays."""
    if deadline <= since:
        return deadline
    moved = max(deadline + max(until - since, MINIMUM), until + MINIMUM)
    whole = moved.replace(second=0, microsecond=0)
    return whole if whole == moved else whole + timedelta(minutes=1)
