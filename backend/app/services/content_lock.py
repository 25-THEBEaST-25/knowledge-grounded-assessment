"""Published assessment content is locked: what a student has been shown must not change under them.

Students see question content in two places, and each publishes it:

- the owner shows the questions (`questions_visible`) of an assessment whose materials were approved: question text and
  maximum marks (services/student_portal.py);
- a result is published: question text, maximum marks and the rubric's criteria (api/assessments.py, my_results).

Assessment.status is deliberately not used: any new material returns it to DRAFT, so uploading notes would lift the
lock. Question.approved is set at the first approval and never cleared.

Hiding the questions or unpublishing withdraws content so that it can be corrected, until students have answered it:
once questions were shown and the assessment has an answer sheet, they stay locked for good, hidden or not. Otherwise
a student's answer, and its mark, would stand under a question the student was never asked."""
import hashlib
import json
import re
from dataclasses import dataclass, replace
from typing import Dict, List

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from backend.app.db import models as m


class PublishedContentLockedError(ValueError):
    """Refused because students have been shown this content (the API answers 409)."""


@dataclass(frozen=True)
class ContentLock:
    questions_shown: bool
    results_published: bool
    answered: bool = False  # shown at some time, and there is an answer sheet: nothing lifts this

    def __bool__(self) -> bool:
        return self.questions_shown or self.results_published or self.answered

    def hiding_questions(self) -> "ContentLock":
        """The lock once this request has hidden the questions."""
        return replace(self, questions_shown=False)

    def for_rubric(self) -> "ContentLock":
        """Students see a rubric only with a published result, and unpublishing withdraws it."""
        return ContentLock(questions_shown=False, results_published=self.results_published)

    def refuse(self, what: str, instead: str = "") -> None:
        """Always raises, saying what is locked, why, and the explicit, audited way to withdraw it first, if any.
        `instead`: another way that this content has."""
        instead = f" {instead}" if instead else ""
        if self.answered:
            raise PublishedContentLockedError(
                f"This assessment is published (students have answered its questions), so {what} cannot be changed. "
                "Nothing was changed. Hiding the questions or unpublishing a result does not lift this: if a question "
                "was wrong, decide the affected marks in the faculty review." + instead)
        why, how = [], []
        if self.results_published:
            why.append("results are published")
            how.append("unpublish every published result with a reason")
        if self.questions_shown:
            why.append("its questions are shown to students")
            how.append("stop showing the questions in the student settings")
        raise PublishedContentLockedError(
            f"This assessment is published ({' and '.join(why)}), so {what} cannot be changed. Nothing was changed. "
            f"To correct it, first {' and '.join(how)}.{instead}")


def questions(db: Session, assessment_id) -> List[m.SubQuestion]:
    return (db.query(m.SubQuestion).join(m.Question, m.SubQuestion.question_id == m.Question.id)
            .filter(m.Question.assessment_id == assessment_id)
            .options(selectinload(m.SubQuestion.model_answer)).all())  # questions_version() asks each for its model answer


def questions_version(rows: List[m.SubQuestion]) -> str:
    """Identifies exactly what students read: question ids, text and maximum marks. Computed, not stored, so the same
    questions always have the same version. Counts every question an approval includes (approve_assessment), approved
    or not, so a model answer waiting for approval does not change it."""
    return _version([sq.full_id, sq.text, sq.max_marks] for sq in rows
                    if sq.text.strip() and sq.model_answer is not None)


def _version(read) -> str:
    return hashlib.sha256(json.dumps(sorted(read)).encode()).hexdigest()


def shown_version(shown: List[Dict]) -> str:
    """questions_version() of what is shown (Assessment.shown_questions)."""
    return _version([q["id"], q["text"], None if q["max_marks"] is None else float(q["max_marks"])] for q in shown)


def show_questions(db: Session, a: m.Assessment) -> None:
    """Called by both actions that can put questions on display: turning the setting on, and an approval. From here on
    students see this list until the owner hides it: new material withdraws the approval, not the questions, and the
    lock keeps their text and marks as they are. Never the model answer or the rubric."""
    if a.questions_visible and a.status == "MATERIALS_APPROVED" and a.shown_questions is None:
        a.shown_questions = as_shown(questions(db, a.id))


def as_shown(rows: List[m.SubQuestion]) -> List[Dict]:
    """The approved questions as students read them: id, text and maximum marks."""
    return [{"id": sq.full_id, "text": sq.text, "max_marks": sq.max_marks}
            for sq in sorted((sq for sq in rows if sq.approved), key=lambda sq: natural(sq.full_id))]


def natural(full_id: str) -> list:
    """Sort key: Q2 before Q10."""
    return [int(t) if t.isdecimal() else t for t in re.split(r"(\d+)", full_id)]


def shown_now(db: Session, a: m.Assessment) -> Dict:
    """For the audit row of a change that may have shown the questions: their version, if students see them now. They
    are locked while shown, so it is also the version students last saw once they are hidden."""
    if a.questions_visible and a.status == "MATERIALS_APPROVED":
        return {"questions_version": questions_version(questions(db, a.id))}
    return {}


def _versions_shown(db: Session, assessment_id) -> List[str]:
    """Every version students were shown, latest first. Empty if they were never shown, or only before versions were
    recorded."""
    payloads = db.scalars(select(m.AuditLog.payload).where(
        m.AuditLog.entity == "assessment", m.AuditLog.entity_id == str(assessment_id),
        m.AuditLog.action.in_(("assessment.approved", "assessment.student_access_changed")),
    ).order_by(m.AuditLog.created_at.desc()))
    return [p["questions_version"] for p in payloads if "questions_version" in (p or {})]


def version_last_shown(db: Session, assessment_id) -> str | None:
    return next(iter(_versions_shown(db, assessment_id)), None)


def changed_since_shown(db: Session, assessment_id) -> bool:
    """Whether students were at some time shown other questions than the present ones. A sheet written on paper may
    answer those, which only the person uploading it can tell."""
    shown = set(_versions_shown(db, assessment_id))
    return bool(shown - {questions_version(questions(db, assessment_id))}) if shown else False


def _ever_shown(db: Session, assessment_id) -> bool:
    """Whether approved questions were ever shown, from the append-only audit log: every change of the setting and every
    approval is recorded there. Turning the setting on and off before the first approval showed nothing."""
    visible = approved = False
    for action, payload in db.execute(select(m.AuditLog.action, m.AuditLog.payload).where(
            m.AuditLog.entity == "assessment", m.AuditLog.entity_id == str(assessment_id),
            m.AuditLog.action.in_(("assessment.approved", "assessment.student_access_changed")),
    ).order_by(m.AuditLog.created_at)):
        if action == "assessment.approved":
            approved = True
        else:
            change = (payload or {}).get("questions_visible", {})
            if change.get("from") and approved:  # they were on display until this change, however that came about
                return True
            visible = change.get("to", visible)
        if visible and approved:
            return True
    return False


def current(db: Session, assessment_id) -> ContentLock:
    shown = db.scalar(select(m.Question.id).join(m.Assessment, m.Question.assessment_id == m.Assessment.id).where(
        m.Assessment.id == assessment_id, m.Assessment.questions_visible.is_(True), m.Question.approved.is_(True)
    ).limit(1))
    published = db.scalar(select(m.AssessmentResult.id).join(
        m.Submission, m.AssessmentResult.submission_id == m.Submission.id).where(
        m.Submission.assessment_id == assessment_id, m.AssessmentResult.published.is_(True)).limit(1))
    has_sheet = db.scalar(select(m.Submission.id).where(m.Submission.assessment_id == assessment_id).limit(1))
    return ContentLock(questions_shown=shown is not None, results_published=published is not None,
                       answered=has_sheet is not None and (shown is not None or _ever_shown(db, assessment_id)))


def hold(db: Session, assessment_id) -> ContentLock:
    """Take the assessment row (PostgreSQL row lock / SQLite write lock) until commit, without changing it, and return
    the lock as it is now. Every content change calls this first, and so does everything that locks content (publishing
    a result, showing the questions, approving, a new answer sheet), so neither can slip in between the other's check
    and its commit."""
    db.execute(update(m.Assessment).where(m.Assessment.id == assessment_id).values(status=m.Assessment.status)
               .execution_options(synchronize_session=False))
    return current(db, assessment_id)
