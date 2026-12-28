"""What students are told when faculty change something they rely on.

One row for each student and event, written in the transaction of the change and its audit row: either all three exist
or none does. No route changes or deletes a notice. It proves that a notice was issued, not that it was read.

A student reads their own notices only, without the faculty member's name, account or audit data. SNAPTIX does not
record who opened the questions, so everyone assigned the assessment at that moment is told."""
import unicodedata
from datetime import datetime, timezone
from typing import Dict, Iterable, List

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services.visible_text import has_visible_text

QUESTIONS_HIDDEN = "questions_hidden"
REMOVED = "removed"
UPLOADS_PAUSED = "uploads_paused"
UPLOADS_RESUMED = "uploads_resumed"
INSTRUCTIONS_CORRECTED = "instructions_corrected"
REPLACEMENT_PERMITTED = "replacement_permitted"
REPLACEMENT_WITHDRAWN = "replacement_withdrawn"
REPLACEMENT_PAUSED = "replacement_paused"
REPLACEMENT_RESUMED = "replacement_resumed"
RESULT_UNPUBLISHED = "result_unpublished"

REASON_MAX = 500


class ReasonError(ValueError):
    """The reason students will read is missing or not usable (the API answers 422)."""


def clean_reason(reason: str | None, what: str) -> str:
    reason = (reason or "").strip()
    if not has_visible_text(reason):
        raise ReasonError(f"Give a reason for {what}. Students will see it. Nothing was changed.")
    if len(reason) > REASON_MAX:
        raise ReasonError(f"The reason must be at most {REASON_MAX} characters. Nothing was changed.")
    if any(unicodedata.category(ch) == "Cc" and ch not in "\n\r\t" for ch in reason):
        raise ReasonError("The reason contains a control character. Nothing was changed.")
    return reason


def assigned_students(db: Session, assessment_id) -> List:
    """The ids of the students assigned the assessment now: on its roster, or with an answer sheet in it."""
    roster = {i for (i,) in db.query(m.AssessmentStudent.student_id).filter_by(assessment_id=assessment_id)}
    sheets = {i for (i,) in db.query(m.Submission.student_id).filter_by(assessment_id=assessment_id)}
    return sorted(roster | sheets)


def tell(db: Session, assessment_id, kind: str, *, reason: str | None = None, details: Dict | None = None,
         students: Iterable | None = None) -> int:
    """Add the notice for `students`, or for everyone assigned now, and return how many were told. The caller commits.
    `details` are shown to students: never put a name, an account or another student's data in them."""
    ids = assigned_students(db, assessment_id) if students is None else list(students)
    db.add_all(m.StudentNotice(student_id=i, assessment_id=assessment_id, kind=kind, reason=reason, details=details or {})
               for i in ids)
    db.flush()
    return len(ids)


def mine(db: Session, user: m.User) -> List[Dict]:
    """The notices of the student linked to this account, newest first."""
    rows = (db.query(m.StudentNotice, m.Assessment.title)
            .join(m.Student, m.StudentNotice.student_id == m.Student.id)
            .join(m.Assessment, m.StudentNotice.assessment_id == m.Assessment.id)
            .filter(m.Student.user_id == user.id)
            .order_by(m.StudentNotice.created_at.desc(), m.StudentNotice.id))
    return [{"id": str(n.id), "assessment_id": str(n.assessment_id), "assessment": title, "kind": n.kind,
             "reason": n.reason, "details": n.details, "at": _aware(n.created_at).isoformat()} for n, title in rows]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)  # SQLite returns naive values
