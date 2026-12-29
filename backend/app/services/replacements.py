"""A second answer sheet for a student who already has one: only with a permission of the owner, and openly.

A permission is for one student and one new sheet, until a closing time of its own; general uploads may be closed. The
student may use it, or the owner by uploading for them. Until then the first sheet still counts, but cannot be published.
Afterwards the new sheet is the current one: the first stays readable with its answers, marks and reviews, is locked, and
leaves the marking queue. A published result must be unpublished with a reason before.

Every function that changes something holds the assessment row (content_lock.hold), as uploading and publishing do: one
permission is used once, and a sheet is never published and replaced at the same moment.

The time of a permission stops while the marking material waits for approval or shown questions are hidden, as for all
uploads (services/upload_pause.py)."""
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, content_lock, upload_pause
from backend.app.services import student_notices as notices


class ReplacementError(ValueError):
    """The request cannot be done as asked (the API answers 422)."""


class ReplacementConflict(ValueError):
    """Refused in the present state (the API answers 409)."""


# ---------- reading ----------
def _unused(db: Session, assessment_id, student_id=None) -> List[m.ReplacementPermission]:
    """Neither used nor withdrawn, and not over."""
    p = m.ReplacementPermission
    rows = db.scalars(select(p).where(p.assessment_id == assessment_id, p.new_submission_id.is_(None), p.withdrawn_at.is_(None),
                                      *([p.student_id == student_id] if student_id else [])).order_by(p.created_at))
    return [r for r in rows if r.interrupted_at is not None or upload_pause.now() < upload_pause.aware(r.closes_at)]


def open_for(db: Session, assessment_id, student_id) -> Optional[m.ReplacementPermission]:
    return next(iter(_unused(db, assessment_id, student_id)), None)


def all_open(db: Session, assessment_id) -> Dict:
    """open_for() of every student of the assessment who has one, by student id, with one query."""
    out: Dict = {}
    for p in _unused(db, assessment_id):
        out.setdefault(p.student_id, p)
    return out


def state(a: m.Assessment, p: m.ReplacementPermission) -> str:
    """open | paused. After the closing time there is no open permission."""
    if a.status != upload_pause.APPROVED or upload_pause.now() >= upload_pause.aware(p.closes_at):
        return "paused"
    return "open"


def view(a: m.Assessment, p: m.ReplacementPermission | None) -> Dict | None:
    return p and {"closes_at": upload_pause.aware(p.closes_at).isoformat(), "state": state(a, p), "reason": p.reason,
                  "requested": p.requested, "hidden": bool(p.interrupted_by_hiding)}


def sheets(db: Session, assessment_id, student_id) -> List[m.Submission]:
    """Oldest first; the last one is current."""
    return list(db.scalars(select(m.Submission).where(m.Submission.assessment_id == assessment_id, m.Submission.student_id == student_id)
                           .order_by(m.Submission.created_at, m.Submission.id)))


def replaced_by(db: Session, sub: m.Submission):
    """The id of the sheet that counts instead of this one, or None."""
    new = db.scalars(select(m.Submission).join(m.ReplacementPermission, m.ReplacementPermission.new_submission_id == m.Submission.id)
                     .where(m.Submission.assessment_id == sub.assessment_id, m.Submission.student_id == sub.student_id)
                     .order_by(m.Submission.created_at.desc()).limit(1)).first()
    return new.id if new is not None and new.id != sub.id and new.created_at >= sub.created_at else None


def of_assessment(db: Session, a: m.Assessment, subs: List[m.Submission]) -> Dict:
    """replaced_by(), replaces() and the open permission of all these sheets of one assessment, by sheet id: the same answers
    with two queries, however many sheets there are."""
    earlier = dict(db.execute(select(m.ReplacementPermission.new_submission_id, m.ReplacementPermission.submission_id).where(
        m.ReplacementPermission.assessment_id == a.id, m.ReplacementPermission.new_submission_id.is_not(None))).all())
    newest: Dict = {}
    for s in subs:
        if s.id in earlier and (s.student_id not in newest or s.created_at > newest[s.student_id].created_at):
            newest[s.student_id] = s
    unused, out = all_open(db, a.id), {}
    for s in subs:
        new = newest.get(s.student_id)
        by = new.id if new is not None and new.id != s.id and new.created_at >= s.created_at else None
        out[s.id] = {"replaced_by": by and str(by), "replaces": str(earlier[s.id]) if s.id in earlier else None,
                     "replacement_open": view(a, None if by else unused.get(s.student_id))}
    return out


def replaces(db: Session, sub: m.Submission):
    return db.scalar(select(m.ReplacementPermission.submission_id).where(m.ReplacementPermission.new_submission_id == sub.id))


def refuse_if_replaced(db: Session, submission_id) -> None:
    sub = db.get(m.Submission, submission_id)
    if sub is not None and replaced_by(db, sub):
        raise ReplacementConflict("This answer sheet was replaced by a newer one, so its answers and marks are kept as they "
                                  "are. Nothing was changed. Work on the student's current sheet.")


def refuse_publishing(db: Session, submission_id) -> None:
    """A student sees one result, that of the current sheet. The caller holds the assessment row."""
    sub = db.get(m.Submission, submission_id)
    if replaced_by(db, sub):
        raise ReplacementConflict("Not published: this answer sheet was replaced. Review and publish the student's current sheet.")
    p = open_for(db, sub.assessment_id, sub.student_id)
    if p is not None:
        when = "once uploads work again" if p.interrupted_at else f"until {upload_pause.aware(p.closes_at):%d %b %Y, %H:%M} UTC"
        raise ReplacementConflict(f"Not published: this student may still send a replacement sheet {when}. Publish after "
                                  "that, or withdraw the permission first.")
    if db.scalar(select(m.AssessmentResult.id).join(m.Submission, m.AssessmentResult.submission_id == m.Submission.id).where(
            m.Submission.assessment_id == sub.assessment_id, m.Submission.student_id == sub.student_id,
            m.Submission.id != sub.id, m.AssessmentResult.published.is_(True)).limit(1)):
        raise ReplacementConflict("Not published: a result from another answer sheet of this student is published. Unpublish "
                                  "it with a reason first.")


# ---------- permitting ----------
def _closing_time(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ReplacementError("Give the closing time with its time zone.")
    if value <= upload_pause.now():
        raise ReplacementError("The closing time for a replacement must be in the future. Nothing was changed.")
    return value


def _refuse_unapproved(a: m.Assessment) -> None:
    if a.status != upload_pause.APPROVED:
        raise ReplacementConflict("The materials wait for approval, so no sheet can be uploaded. Nothing was changed. Approve "
                                  "them first, then permit the replacement.")


def _student(db: Session, roll_no: str) -> m.Student:
    student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no or "")).first()
    if student is None:
        raise LookupError("This roll number is not in the assessment.")
    return student


def _give(db: Session, a: m.Assessment, actor, student: m.Student, sheet: m.Submission, reason: str, closes_at: datetime,
          requested: bool) -> None:
    db.add(m.ReplacementPermission(assessment_id=a.id, student_id=student.id, submission_id=sheet.id, reason=reason,
                                   closes_at=closes_at, requested=requested, permitted_by=actor.user_id))
    db.flush()
    notices.tell(db, a.id, notices.REPLACEMENT_PERMITTED, reason=reason, students=[student.id],
                 details={"deadline": closes_at.isoformat(), "requested": requested})
    audit.log(db, actor, "submission.replacement_permitted", "submission", sheet.id,
              {"roll_no": student.roll_no, "reason": reason, "closes_at": closes_at.isoformat(), "requested": requested})


def permit(db: Session, a: m.Assessment, actor, roll_no: str, *, reason: str, closes_at: datetime, requested: bool = False) -> None:
    """The caller checked that this is the owner, and commits. `requested`: faculty ask for the new sheet, rather than allow it."""
    reason = notices.clean_reason(reason, "the replacement")
    content_lock.hold(db, a.id)
    db.refresh(a)
    closes_at = _closing_time(closes_at)
    student = _student(db, roll_no)
    mine = sheets(db, a.id, student.id)
    if not mine:
        raise LookupError("This student has no answer sheet in this assessment, so there is nothing to replace.")
    _refuse_unapproved(a)
    if _published(db, mine):
        raise ReplacementConflict("The student's result is published. Nothing was changed. Unpublish it with a reason first, "
                                  "then permit the replacement.")
    if open_for(db, a.id, student.id):
        raise ReplacementConflict("This student may already send a replacement. Nothing was changed.")
    _give(db, a, actor, student, mine[-1], reason, closes_at, requested)


def permit_affected(db: Session, a: m.Assessment, actor, *, reason: str, closes_at: datetime) -> Dict:
    """With a correction of the instructions: for every student on the roster whose current sheet is their own upload. One
    whose result was ever published is named instead, for the owner to decide. The caller holds the assessment row."""
    closes_at = _closing_time(closes_at)
    _refuse_unapproved(a)
    out: Dict[str, List[str]] = {"permitted": [], "already_permitted": [], "published_before": []}
    for student in db.query(m.Student).join(m.AssessmentStudent, m.AssessmentStudent.student_id == m.Student.id).filter(
            m.AssessmentStudent.assessment_id == a.id).order_by(m.Student.roll_no):
        mine = sheets(db, a.id, student.id)
        if not mine or student.user_id is None or mine[-1].submitted_by_user_id != student.user_id:
            continue
        if _ever_published(db, mine):
            out["published_before"].append(student.roll_no)
        elif open_for(db, a.id, student.id):
            out["already_permitted"].append(student.roll_no)
        else:
            _give(db, a, actor, student, mine[-1], reason, closes_at, requested=False)
            out["permitted"].append(student.roll_no)
    return out


def _results(db: Session, mine: List[m.Submission]) -> List[m.AssessmentResult]:
    return list(db.scalars(select(m.AssessmentResult).where(m.AssessmentResult.submission_id.in_([s.id for s in mine]))
                           .execution_options(populate_existing=True)))


def _published(db: Session, mine) -> bool:
    return any(r.published for r in _results(db, mine))


def _ever_published(db: Session, mine) -> bool:
    results = _results(db, mine)
    return any(r.published for r in results) or db.scalar(select(m.AuditLog.id).where(
        m.AuditLog.entity == "assessment_result", m.AuditLog.entity_id.in_([str(r.id) for r in results]),
        m.AuditLog.action.in_(("result.published", "result.republished"))).limit(1)) is not None


def withdraw(db: Session, a: m.Assessment, actor, roll_no: str, reason: str) -> None:
    """End a permission that was not used. The first sheet counts, and can be published again."""
    reason = notices.clean_reason(reason, "withdrawing the permission")
    content_lock.hold(db, a.id)
    student = _student(db, roll_no)
    p = open_for(db, a.id, student.id)
    if p is None:
        raise LookupError("This student has no open permission for a replacement.")
    _withdraw(db, p, student, actor, reason)
    notices.tell(db, a.id, notices.REPLACEMENT_WITHDRAWN, reason=reason, students=[student.id])


def removed_from_roster(db: Session, a: m.Assessment, student: m.Student, actor, reason: str) -> bool:
    """The end of uploads for this student includes a permission. The notice of the removal says so."""
    p = open_for(db, a.id, student.id)
    if p is not None:
        _withdraw(db, p, student, actor, reason)
    return p is not None


def _withdraw(db: Session, p: m.ReplacementPermission, student: m.Student, actor, reason: str) -> None:
    p.withdrawn_at = upload_pause.now()
    db.flush()
    audit.log(db, actor, "submission.replacement_withdrawn", "submission", p.submission_id, {"roll_no": student.roll_no, "reason": reason})


# ---------- using ----------
def allowed(db: Session, assessment_id, student: m.Student) -> Optional[m.ReplacementPermission]:
    """Before a sheet is stored, with the assessment row held: None for a first sheet, else the permission it uses."""
    if not sheets(db, assessment_id, student.id):
        return None
    p = open_for(db, assessment_id, student.id)
    if p is None:
        raise ReplacementConflict(f"{student.roll_no} already has an answer sheet in this assessment. Nothing was uploaded. To "
                                  "accept another one, the owner first permits a replacement, with a reason, on the assessment page.")
    return p


def use(db: Session, p: m.ReplacementPermission, sub: m.Submission, actor, roll_no: str) -> None:
    p.new_submission_id = sub.id
    db.flush()
    audit.log(db, actor, "submission.replaced", "submission", p.submission_id, {"roll_no": roll_no, "replacement": str(sub.id)})


# ---------- time lost ----------
def interrupt(db: Session, a: m.Assessment, actor, *, hiding: bool = False) -> None:
    """Called before approved material changes, and when shown questions are hidden: see upload_pause."""
    for p in _unused(db, a.id):
        started = p.interrupted_at is None
        if started and a.status != upload_pause.APPROVED:
            continue
        p.interrupted_at = p.interrupted_at or upload_pause.now()
        p.interrupted_by_hiding = p.interrupted_by_hiding or hiding
        if started:
            notices.tell(db, a.id, notices.REPLACEMENT_PAUSED, students=[p.student_id])
            audit.log(db, actor, "submission.replacement_paused", "submission", p.submission_id, {"closes_at": _iso(p.closes_at)})


def resume_if_over(db: Session, a: m.Assessment, actor) -> None:
    """Called where upload_pause.resume_if_over is: each closing time moves by the time lost."""
    for p in _unused(db, a.id):
        if p.interrupted_at is None:
            continue
        p.interrupted_by_hiding = p.interrupted_by_hiding and not a.questions_visible
        if a.status != upload_pause.APPROVED or p.interrupted_by_hiding:
            continue
        before = upload_pause.aware(p.closes_at)
        p.closes_at = upload_pause.credited(before, upload_pause.aware(p.interrupted_at), upload_pause.now())
        p.interrupted_at = None
        notices.tell(db, a.id, notices.REPLACEMENT_RESUMED, details={"deadline": _iso(p.closes_at)}, students=[p.student_id])
        audit.log(db, actor, "submission.replacement_resumed", "submission", p.submission_id,
                  {"closes_at": {"from": before.isoformat(), "to": _iso(p.closes_at)}})


def _iso(value: datetime) -> str:
    return upload_pause.aware(value).isoformat()
