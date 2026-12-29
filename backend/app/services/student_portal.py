"""What a student account sees of an assessment, and the one thing it may do: upload its own answer sheet.

A student is assigned an assessment when its roll number is on the roster (assessment_students) or has a submission in
it. An assigned student sees the title, subject and instructions; the questions (text and maximum marks only) once the
owner makes them visible and the materials are approved; the status of its own submissions in plain words; and
nothing else: no model answer, rubric, reference material, AI proposal or other student's work. Marks are only ever
read from published results (api/assessments.py, /students/me/results).

Owners manage the roster and these settings. Every change is audited.

An answer sheet is accepted only for the questions its student was shown. Shown questions can still be corrected while
nobody has submitted, so the assignment names the version it shows (questions_version) and the upload sends it back.
The same holds for the instructions ("answer any two"), separately: they are shown without the questions too, and
faculty may change them, for example to say when to upload, while the questions stay as they were."""
import hashlib
import unicodedata
from typing import Dict, List

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, content_lock, instructions, replacements, upload_pause
from backend.app.services import student_notices as notices
from backend.app.services import submission_service as subs
from backend.app.services.audit import Actor

INSTRUCTIONS_LIMIT = instructions.LIMIT
ROSTER_BATCH_LIMIT = 500


_PAUSED = "Uploads are paused while your faculty updates the marking material. Nothing was submitted."
_PAUSED_BY_HIDING = "Uploads are paused while the questions are hidden. Nothing was submitted."


class StudentPortalError(ValueError):
    """The request cannot be done as asked (422)."""


class AlreadySubmitted(ValueError):
    """The student already has a submission in this assessment (409)."""


class StaleQuestions(ValueError):
    """The questions or instructions are no longer the ones the student was shown (409)."""


def student_of(db: Session, user: m.User) -> m.Student | None:
    return db.query(m.Student).filter_by(user_id=user.id).first()


def assigned_ids(db: Session, student: m.Student) -> set:
    roster = {r.assessment_id for r in db.query(m.AssessmentStudent.assessment_id).filter_by(student_id=student.id)}
    submitted = {r.assessment_id for r in db.query(m.Submission.assessment_id).filter_by(student_id=student.id)}
    return roster | submitted


def is_assigned(db: Session, student: m.Student, assessment_id) -> bool:
    return bool(
        db.query(m.AssessmentStudent.id).filter_by(student_id=student.id, assessment_id=assessment_id).first()
        or db.query(m.Submission.id).filter_by(student_id=student.id, assessment_id=assessment_id).first())


# Plain words for students. Internal states, errors and confidence values are for faculty only.
_STATUS = {
    "UPLOADED": "Received", "PROCESSING": "Received: being read",
    "EXTRACTED": "Being marked by your faculty", "NEEDS_REVIEW": "Being marked by your faculty",
    "EVALUATING": "Being marked by your faculty", "EVALUATED": "Being marked by your faculty",
    "FINAL": "Marked: waiting to be published",
    "FAILED": "Received: your faculty is checking it",
}


def _submission_view(db: Session, sub: m.Submission, user: m.User) -> Dict:
    res = db.query(m.AssessmentResult).filter_by(submission_id=sub.id).first()
    published = bool(res and res.published)
    return {
        "id": str(sub.id), "filename": sub.filename, "submitted_at": upload_pause.aware(sub.created_at).isoformat(),
        "by_you": sub.submitted_by_user_id == user.id,
        "status": ("Replaced by your newer sheet" if replacements.replaced_by(db, sub) else
                   "Result published" if published else _STATUS.get(sub.status, "Received")),
        "published": published,
    }


def _refuse_stale_questions(db: Session, a: m.Assessment, seen: str) -> None:
    """The caller holds the assessment row, so the questions cannot change before the sheet is stored. `seen` is the
    version the student's page showed, or empty if it showed no questions."""
    now = content_lock.questions_version(content_lock.questions(db, a.id))
    if a.questions_visible:
        if seen != now:
            raise StaleQuestions("The questions have changed since you opened this page. Nothing was submitted. Reload "
                                 "it, check your answers against the questions shown now, then submit again.")
        return
    # Hidden: a reloaded page shows no questions, so compare what students were last shown, if anything.
    if (seen or content_lock.version_last_shown(db, a.id) or now) != now:
        raise StaleQuestions("The questions were changed after students saw them, and the new ones are not shown yet. "
                             "Nothing was submitted. Your faculty must show them before you can submit.")


def _refuse_stale_instructions(a: m.Assessment, seen: str) -> None:
    if seen != (instructions.version(a.instructions) or ""):
        raise StaleQuestions("The instructions have changed since you opened this page. Nothing was submitted. Reload "
                             "it, check your answers against the instructions shown now, then submit again.")


def assessment_view(db: Session, a: m.Assessment, student: m.Student, user: m.User, *, detail: bool) -> Dict:
    state = upload_pause.state(a)
    mine = (db.query(m.Submission).filter_by(assessment_id=a.id, student_id=student.id)
            .order_by(m.Submission.created_at).all())
    permission = replacements.open_for(db, a.id, student.id)
    view = {
        "id": str(a.id), "title": a.title, "subject": a.subject.name if a.subject else "",
        "instructions": a.instructions or "",
        "questions_available": a.shown_questions is not None,  # not the approval: content_lock.show_questions
        "uploads": state, "uploads_close_at": upload_pause.aware(a.uploads_close_at).isoformat() if a.uploads_close_at else None,
        "uploads_wait_for_questions": bool(a.interrupted_by_hiding),  # else a pause waits for the approval
        "can_upload": replacements.state(a, permission) == "open" if permission else state == "open" and not mine,
        "replacement": replacements.view(a, permission),
        "submissions": [_submission_view(db, s, user) for s in mine],
    }
    if detail:
        view["instructions_version"] = instructions.version(a.instructions)
        view["questions"] = a.shown_questions or []
        view["questions_version"] = None if a.shown_questions is None else content_lock.shown_version(a.shown_questions)
    return view


def my_assessments(db: Session, user: m.User) -> List[Dict]:
    student = student_of(db, user)
    if student is None:
        return []
    rows = db.query(m.Assessment).filter(m.Assessment.id.in_(assigned_ids(db, student))).all()
    return [assessment_view(db, a, student, user, detail=False) for a in sorted(rows, key=lambda a: a.created_at,
                                                                              reverse=True)]


def assigned_assessment(db: Session, user: m.User, assessment_id) -> tuple[m.Assessment, m.Student]:
    """The assessment if this student is assigned it. LookupError otherwise, the same for a missing one."""
    student = student_of(db, user)
    a = db.get(m.Assessment, assessment_id) if student is not None else None
    if a is None or not is_assigned(db, student, a.id):
        raise LookupError("Assessment not found")
    return a, student


def student_upload(db: Session, a: m.Assessment, student: m.Student, user: m.User, *, filename: str,
                   content: bytes, questions_version: str = "", instructions_version: str = "") -> Dict:
    """The student's own answer sheet, checked as a faculty upload is (type, content, size), once per assessment, and
    only for the questions and instructions the student was shown."""
    content_lock.hold(db, a.id)  # until commit: neither the settings nor the questions change under these checks
    db.refresh(a)
    if not is_assigned(db, student, a.id):  # removed from the roster since the request began
        raise LookupError("Assessment not found")
    permission = replacements.open_for(db, a.id, student.id)
    state = replacements.state(a, permission) if permission else upload_pause.state(a)
    if state != "open":
        raise StudentPortalError({
            "closed": "Uploads are not open for this assessment.",
            "paused": (_PAUSED_BY_HIDING if (permission or a).interrupted_by_hiding else _PAUSED)
            + (" Your deadline will be moved by the time lost." if a.uploads_close_at or permission else ""),
            "not_ready": "This assessment is not ready for answers yet.",
            "deadline_passed": "The deadline for uploads has passed.",
        }[state])
    earlier = replacements.sheets(db, a.id, student.id)
    if earlier and permission is None:
        raise AlreadySubmitted("You have already submitted an answer sheet for this assessment. "
                               "Ask your faculty if it needs to be replaced.")
    if hashlib.sha256(content).hexdigest() in {s.file_sha256 for s in earlier}:
        raise AlreadySubmitted("This is the same file as an answer sheet you already submitted, so nothing was replaced. "
                               "Your first sheet still counts. You can still send a corrected one.")
    _refuse_stale_questions(db, a, questions_version)
    _refuse_stale_instructions(a, instructions_version)
    out = subs.upload_submission(db, a, roll_no=student.roll_no, student_name=student.name, filename=filename,
                                 content=content, actor=Actor(user.name, user.id), submitted_by=user.id,
                                 answers_current_questions=True)  # just checked against what the student was shown
    return out


# ---------- owners ----------
def _clean_roll(value: str) -> str:
    roll = (value or "").strip()
    if not roll:
        raise StudentPortalError("A roll number is empty.")
    if len(roll) > 50:
        raise StudentPortalError(f"Roll number {roll[:20]!r}… is too long (at most 50 characters).")
    if any(unicodedata.category(ch) == "Cc" for ch in roll):
        raise StudentPortalError("A roll number contains a control character.")
    return roll


def add_to_roster(db: Session, a: m.Assessment, actor: Actor, entries: List[Dict]) -> Dict:
    """Add roll numbers (with an optional name for a student not on record yet). Existing students keep their name."""
    if not entries:
        raise StudentPortalError("Give at least one roll number.")
    if len(entries) > ROSTER_BATCH_LIMIT:
        raise StudentPortalError(f"At most {ROSTER_BATCH_LIMIT} roll numbers at a time.")
    added, already = [], []
    for e in entries:
        roll = _clean_roll(e.get("roll_no", ""))
        name = (e.get("name") or "").strip()[:200]
        if any(unicodedata.category(ch) == "Cc" for ch in name):
            raise StudentPortalError("A student name contains a control character.")
        student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll)).first()
        if student is None:
            student = m.Student(roll_no=roll, name=name or roll)
            db.add(student)
            db.flush()
        if db.query(m.AssessmentStudent.id).filter_by(assessment_id=a.id, student_id=student.id).first():
            already.append(student.roll_no)
            continue
        db.add(m.AssessmentStudent(assessment_id=a.id, student_id=student.id, added_by=actor.user_id))
        db.flush()
        added.append(student.roll_no)
    if added:
        audit.log(db, actor, "roster.added", "assessment", a.id, {"roll_nos": added})
    return {"added": added, "already_on_roster": already}


def remove_from_roster(db: Session, a: m.Assessment, actor: Actor, roll_no: str, reason: str | None) -> None:
    """Removes the roster row only, for a reason the student reads. A submission the student has stays, with its marks
    and result, and keeps the assessment assigned. Takes the assessment row as an upload does: either the sheet arrives
    first and stays, or it is refused."""
    reason = notices.clean_reason(reason, "removing this student")
    content_lock.hold(db, a.id)
    student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no or "")).first()
    row = student and db.query(m.AssessmentStudent).filter_by(assessment_id=a.id, student_id=student.id).first()
    if not row:
        raise LookupError("This roll number is not on the roster.")
    db.delete(row)
    withdrawn = replacements.removed_from_roster(db, a, student, actor, reason)
    submitted = db.query(m.Submission.id).filter_by(assessment_id=a.id, student_id=student.id).first() is not None
    notices.tell(db, a.id, notices.REMOVED, reason=reason, students=[student.id],
                 details={"submitted": submitted, **({"replacement_withdrawn": True} if withdrawn else {})})
    audit.log(db, actor, "roster.removed", "assessment", a.id,
              {"roll_no": student.roll_no, "reason": reason, "submitted": submitted})


def roster_view(db: Session, a: m.Assessment) -> List[Dict]:
    on_roster = {r.student_id for r in db.query(m.AssessmentStudent).filter_by(assessment_id=a.id)}
    submitted = {r.student_id for r in db.query(m.Submission.student_id).filter_by(assessment_id=a.id)}
    permissions = replacements.all_open(db, a.id)
    out = []
    for st in db.query(m.Student).filter(m.Student.id.in_(on_roster | submitted)):
        out.append({"roll_no": st.roll_no, "name": st.name, "on_roster": st.id in on_roster,
                    "has_account": st.user_id is not None, "submitted": st.id in submitted})
        if permission := permissions.get(st.id):
            out[-1]["replacement"] = replacements.view(a, permission)
    return sorted(out, key=lambda r: r["roll_no"].casefold())


def update_access(db: Session, a: m.Assessment, actor: Actor, changes: Dict) -> Dict:
    """instructions, questions_visible, student_uploads_open, uploads_close_at (ISO time or None). Hiding questions on
    display also needs hide_reason: students are told, and read it."""
    lock = content_lock.hold(db, a.id)
    db.refresh(a)
    before, new_deadline = access_view(a), False
    hiding = lock.questions_shown and not changes.get("questions_visible", True)
    reason = notices.clean_reason(changes.get("hide_reason"), "hiding the questions") if hiding else None
    if not changes.get("questions_visible", a.questions_visible):  # hiding them in this request withdraws them
        lock = lock.hiding_questions()
    if "instructions" in changes:
        text = instructions.clean(changes["instructions"])
        if text != (a.instructions or ""):
            instructions.refuse_ordinary_change(db, a.id, lock)
        a.instructions = text or None
    for field in ("questions_visible", "student_uploads_open"):
        if field in changes:
            setattr(a, field, bool(changes[field]))
    if "uploads_close_at" in changes:
        value = changes["uploads_close_at"]
        if value is not None and value.tzinfo is None:
            raise StudentPortalError("Give the deadline with its time zone.")
        new_deadline = value != upload_pause.aware(a.uploads_close_at)
        if new_deadline:
            a.uploads_close_at = value
            upload_pause.deadline_set_by_owner(a)
    hidden = [q["id"] for q in a.shown_questions or []] or [
        sq.full_id for sq in content_lock.questions(db, a.id) if sq.question.approved] if hiding else []
    if not a.questions_visible:
        a.shown_questions = None
    content_lock.show_questions(db, a)
    time_back = hiding and upload_pause.questions_hidden(a, uploads_worked=before["uploads"] == "open")
    if hiding:
        replacements.interrupt(db, a, actor, hiding=True)
    upload_pause.resume_if_over(db, a, actor, deadline_just_set=new_deadline)
    replacements.resume_if_over(db, a, actor)
    db.flush()
    after = access_view(a)
    if after != before:
        payload = {k: {"from": before[k], "to": after[k]} for k in after if after[k] != before[k]}
        if hiding:
            told = notices.tell(db, a.id, notices.QUESTIONS_HIDDEN, reason=reason,
                                details={"deadline_moves": time_back and a.uploads_close_at is not None})
            payload.update(hide_reason=reason, questions_hidden=hidden, students_told=told)
        if "questions_visible" in payload:
            payload.update(content_lock.shown_now(db, a))
        audit.log(db, actor, "assessment.student_access_changed", "assessment", a.id, payload)
    return after


def access_view(a: m.Assessment) -> Dict:
    return {"instructions": a.instructions or "", "questions_visible": bool(a.questions_visible),
            "student_uploads_open": bool(a.student_uploads_open),
            "uploads_close_at": upload_pause.aware(a.uploads_close_at).isoformat() if a.uploads_close_at else None,
            "uploads": upload_pause.state(a)}

