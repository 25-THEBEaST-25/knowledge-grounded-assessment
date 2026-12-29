"""The instructions students work under ("answer any two"): locked once a student has submitted under them, corrected
only openly, and every version kept.

An ordinary change (services/student_portal.py) is refused as soon as a student has uploaded their own sheet, and while
content_lock says that the assessment is published. A correction needs a reason. It tells every assigned student, with
both texts, and changes no answer sheet, mark or review. The versions are read from the append-only audit log, which has
held both texts of every change since instructions exist; nothing is stored twice.

Every answer sheet records the task it was uploaded for (`task_now`, Submission.task), and nothing changes that record."""
import hashlib
from datetime import datetime
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, content_lock, replacements
from backend.app.services import student_notices as notices
from backend.app.services.visible_text import has_visible_text

LIMIT = 5000
CORRECTED = "assessment.instructions_corrected"
CORRECT_INSTEAD = ("You can correct the instructions with a reason instead: students are told, and the earlier text is kept.")


class InstructionsError(ValueError):
    """The text cannot be saved as asked (the API answers 422)."""


def clean(text: str | None) -> str:
    text = (text or "").strip()
    if len(text) > LIMIT:
        raise InstructionsError(f"Instructions are too long (at most {LIMIT} characters).")
    return text


def version(text: str | None) -> str | None:
    return hashlib.sha256(text.encode()).hexdigest() if text else None


def answered(db: Session, assessment_id) -> bool:
    """Whether a student has uploaded their own sheet, so has answered under the instructions on the page."""
    return db.scalar(select(m.Submission.id).join(m.Student, m.Submission.student_id == m.Student.id).where(
        m.Submission.assessment_id == assessment_id, m.Submission.submitted_by_user_id == m.Student.user_id).limit(1)) is not None


def refuse_ordinary_change(db: Session, assessment_id, lock: content_lock.ContentLock) -> None:
    if lock:
        lock.refuse("the instructions for students", instead="" if lock.results_published else CORRECT_INSTEAD)
    if answered(db, assessment_id):
        raise content_lock.PublishedContentLockedError(
            f"Students have submitted answers under these instructions, so they cannot simply be changed. Nothing was "
            f"changed. {CORRECT_INSTEAD}")


def correct(db: Session, a: m.Assessment, actor, text: str, reason: str, replacements_until: datetime | None) -> Dict:
    """The caller checked the permission, and commits. `replacements_until`: students who answered may send a new sheet until
    then; None: they may not. Returns who may, and who was left out (replacements.permit_affected)."""
    text = clean(text)
    if not has_visible_text(text):
        raise InstructionsError("Write the corrected instructions. Nothing was changed.")
    reason = notices.clean_reason(reason, "correcting the instructions")
    lock = content_lock.hold(db, a.id)
    db.refresh(a)
    if lock.results_published:
        raise content_lock.PublishedContentLockedError(
            "Results of this assessment are published, so the instructions cannot be corrected. Nothing was changed. "
            "First unpublish every published result with a reason.")
    before = a.instructions or ""
    if text == before:
        raise InstructionsError("These are the present instructions. Nothing was changed.")
    if not lock and not answered(db, a.id):
        raise InstructionsError("No student has answered under these instructions yet: change them in the student "
                                "settings. Nothing was changed.")
    a.instructions = text
    told = notices.tell(db, a.id, notices.INSTRUCTIONS_CORRECTED, reason=reason, details={"from": before, "to": text})
    audit.log(db, actor, CORRECTED, "assessment", a.id, {"from": before, "to": text, "reason": reason, "students_told": told})
    db.flush()
    if replacements_until is None:
        return {}
    return replacements.permit_affected(db, a, actor, reason=reason, closes_at=replacements_until)


def history(db: Session, a: m.Assessment) -> List[Dict]:
    """Every version, oldest first. `reason` only for a correction; `at` and `by` are null if the first text was set
    without an audit row."""
    out: List[Dict] = []

    def add(text, row=None, reason=None):
        out.append({"version": len(out) + 1, "text": text, "version_id": version(text), "at": row and row.created_at,
                    "by": row and row.actor, "correction": reason is not None, "reason": reason})
    for row in db.scalars(select(m.AuditLog).where(
            m.AuditLog.entity == "assessment", m.AuditLog.entity_id == str(a.id),
            m.AuditLog.action.in_(("assessment.student_access_changed", CORRECTED))).order_by(m.AuditLog.created_at)):
        payload = row.payload or {}
        change = payload if row.action == CORRECTED else payload.get("instructions")
        if not change:
            continue
        if not out and change["from"]:
            add(change["from"])
        add(change["to"], row, payload["reason"] if row.action == CORRECTED else None)
    if not out and a.instructions:
        add(a.instructions)
    return out


# ---------- what a sheet was uploaded for ----------
def task_now(db: Session, a: m.Assessment, *, by_student: bool) -> Dict:
    """Recorded with a new sheet, while the assessment row is held. `questions_shown`: students have seen exactly these
    questions here, now or before they were hidden."""
    rows = content_lock.questions(db, a.id)
    now = content_lock.questions_version(rows)
    return {"by_student": by_student, "questions": content_lock.as_shown(rows), "questions_version": now,
            "questions_shown": a.shown_questions is not None or content_lock.version_last_shown(db, a.id) == now,
            "instructions": a.instructions or "", "instructions_version": version(a.instructions)}


def task_view(db: Session, sub: m.Submission) -> Dict | None:
    """For the review page: the record, and whether each part is still what applies. None: from before it was recorded."""
    if sub.task is None:
        return None
    a = db.get(m.Assessment, sub.assessment_id)
    return {**sub.task, "instructions_current": sub.task["instructions_version"] == version(a.instructions),
            "questions_current": sub.task["questions_version"] == content_lock.questions_version(content_lock.questions(db, a.id))}
