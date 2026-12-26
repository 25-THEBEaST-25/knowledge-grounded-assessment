"""Published assessment content is locked: what a student has been shown must not change under them.

Students see question content in two places, and each publishes it:

- the owner shows the questions (`questions_visible`) of an assessment whose materials were approved: question text and
  maximum marks (services/student_portal.py);
- a result is published: question text, maximum marks and the rubric's criteria (api/assessments.py, my_results).

Assessment.status is deliberately not used: any new material returns it to DRAFT, so uploading notes would lift the
lock. Question.approved is set at the first approval and never cleared."""
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.db import models as m


class PublishedContentLockedError(ValueError):
    """Refused because students have been shown this content (the API answers 409)."""


@dataclass(frozen=True)
class ContentLock:
    questions_shown: bool
    results_published: bool

    def __bool__(self) -> bool:
        return self.questions_shown or self.results_published

    def refuse(self, what: str) -> None:
        """Always raises, saying what is locked, why, and the explicit, audited way to withdraw it first."""
        why, how = [], []
        if self.results_published:
            why.append("results are published")
            how.append("unpublish every published result with a reason")
        if self.questions_shown:
            why.append("its questions are shown to students")
            how.append("stop showing the questions in the student settings")
        raise PublishedContentLockedError(
            f"This assessment is published ({' and '.join(why)}), so {what} cannot be changed. Nothing was changed. "
            f"To correct it, first {' and '.join(how)}.")


def current(db: Session, assessment_id) -> ContentLock:
    shown = db.scalar(select(m.Question.id).join(m.Assessment, m.Question.assessment_id == m.Assessment.id).where(
        m.Assessment.id == assessment_id, m.Assessment.questions_visible.is_(True), m.Question.approved.is_(True)
    ).limit(1))
    published = db.scalar(select(m.AssessmentResult.id).join(
        m.Submission, m.AssessmentResult.submission_id == m.Submission.id).where(
        m.Submission.assessment_id == assessment_id, m.AssessmentResult.published.is_(True)).limit(1))
    return ContentLock(questions_shown=shown is not None, results_published=published is not None)


def hold(db: Session, assessment_id) -> ContentLock:
    """Take the assessment row (PostgreSQL row lock / SQLite write lock) until commit, without changing it, and return
    the lock as it is now. Every content change and everything that publishes content (publishing a result, showing the
    questions, approving) calls this first, so neither can slip in between the other's check and its commit."""
    db.execute(update(m.Assessment).where(m.Assessment.id == assessment_id).values(status=m.Assessment.status)
               .execution_options(synchronize_session=False))
    return current(db, assessment_id)
