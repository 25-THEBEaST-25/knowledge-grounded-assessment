import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import List, Optional
from weakref import WeakValueDictionary

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.api import access, accounts
from backend.app.api.access import GRADE, MANAGE, PUBLISH, VIEW, Caller
from backend.app.db import models as m
from backend.app.db.session import get_db, is_busy, new_session
from backend.app.schemas.request_body import RequestBody
from backend.app.services import materials_service as mat
from backend.app.services import audit, content_lock, document_sandbox, instructions, photo_metadata, read_models, replacements, review_service, storage, submission_service as subs, terms, upload_pause
from backend.app.services import student_notices as notices
from backend.app.services import student_portal as portal
from backend.app.services.answer_sheet import extension
from backend.app.services.pdf_utils import render_pdf_pages

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Assessment"])


def _u(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise HTTPException(404, "Not found")


def _a(db: Session, who: Caller, assessment_id: str, action: str) -> m.Assessment:
    return access.assessment(db, who, assessment_id, action)


def _sub(db: Session, who: Caller, submission_id: str, action: str) -> m.Submission:
    """The submission if the caller may do `action` on its assessment. Not a member: 404, as for a missing one."""
    s = db.get(m.Submission, _u(submission_id))
    if s is None:
        raise HTTPException(404, "Submission not found")
    try:
        access.check(db, who, db.get(m.Assessment, s.assessment_id), action)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise HTTPException(404, "Submission not found")
        raise
    return s


def _response(db: Session, who: Caller, response_id: str, action: str) -> m.StudentResponse:
    r = db.get(m.StudentResponse, _u(response_id))
    if r is None:
        raise HTTPException(404, "Response not found")
    try:
        _sub(db, who, str(r.submission_id), action)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise HTTPException(404, "Response not found")
        raise
    return r


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (mat.RubricInUseError, mat.MaxMarksInUseError, subs.ReviewedSubmissionError, subs.SubmissionBusyError,
            subs.QuestionsChangedError, review_service.ReviewConflictError, content_lock.PublishedContentLockedError,
            replacements.ReplacementConflict) as exc:
        raise HTTPException(409, str(exc))
    except (mat.MaterialError, subs.SubmissionError, review_service.ReviewError, notices.ReasonError) as exc:
        raise HTTPException(422, str(exc))


class AssessmentIn(RequestBody):
    subject_code: str = Field(min_length=1, max_length=50)
    subject_name: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)


class CriterionIn(RequestBody):
    code: Optional[str] = Field(default=None, max_length=20)
    description: str = Field(min_length=3)
    max_marks: float = Field(gt=0, allow_inf_nan=False)
    partial_credit: bool = False


class SubQuestionPatch(RequestBody):
    text: Optional[str] = None
    max_marks: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    # Needed when max_marks changes on a question whose answers are already marked.
    marks_reason: Optional[str] = Field(default=None, max_length=review_service.MARKS_REASON_MAX)
    model_answer: Optional[str] = None
    criteria: Optional[List[CriterionIn]] = None


class TextPatch(RequestBody):
    text: str


class ReviewIn(RequestBody):
    action: str
    final_marks: Optional[float] = None
    comment: str = ""
    max_marks: Optional[float] = None  # the maximum shown to the reviewer: marks decided out of another are refused
    ai_marks: Optional[float] = None  # the AI marks shown to the reviewer: ACCEPT is refused if they are others now
    texts_version: Optional[str] = None  # names the texts shown to the reviewer: 409 if one was changed since


# ---------- faculty: setup ----------
@router.post("/assessments", status_code=201)
def create_assessment(body: AssessmentIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """A faculty account that creates an assessment becomes its owner."""
    a = mat.create_assessment(db, subject_code=body.subject_code, subject_name=body.subject_name, title=body.title, actor=who.actor)
    db.flush()
    db.add(m.AssessmentMember(assessment_id=a.id, user_id=who.user.id, role="owner", can_publish=True,
                              added_by=who.user.id))
    audit.log(db, who.actor, "member.added", "assessment", a.id,
              {"user_id": str(who.user.id), "role": "owner", "can_publish": True})
    db.commit()
    return {"id": str(a.id), "status": a.status}


@router.get("/assessments")
def list_assessments(db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """Admins see every assessment (to assign owners: titles only, no marks or answer sheets); a faculty account sees
    those it is a member of, with its role."""
    q = db.query(m.Assessment).order_by(m.Assessment.created_at.desc())
    roles = {}
    if who.role == "faculty":
        rows = db.query(m.AssessmentMember).filter_by(user_id=who.user.id).all()
        roles = {r.assessment_id: r for r in rows}
        q = q.filter(m.Assessment.id.in_(list(roles)))
    out = []
    for a in q:
        item = {"id": str(a.id), "title": a.title, "status": a.status, "is_demo": a.is_demo, "subject": a.subject.name, **terms.of(a)}
        if a.id in roles:
            item["my_role"] = roles[a.id].role
            item["can_publish"] = access.allows(roles[a.id], PUBLISH)
        out.append(item)
    return out


@router.get("/assessments/{assessment_id}")
def get_assessment(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    a = _a(db, who, assessment_id, VIEW)
    member = access.membership(db, who, a.id)
    lock = content_lock.current(db, a.id)
    return {"id": str(a.id), "title": a.title, "status": a.status, "is_demo": a.is_demo, "subject": a.subject.name, **terms.of(a),
            # what this caller may do, so the page can hide what the server would refuse (the server still checks)
            "my_role": member.role if member else None,
            "can_publish": access.allows(member, PUBLISH),
            "can_manage": access.allows(member, MANAGE),
            # why question content is locked, if it is (services/content_lock.py)
            "content_lock": {"questions_shown": lock.questions_shown, "results_published": lock.results_published,
                             "answered": lock.answered},
            # students have submitted under the instructions: only a correction with a reason changes them
            "instructions_answered": instructions.answered(db, a.id),
            # an answer sheet then needs the uploader's confirmation (upload_submission)
            "questions_changed_since_shown": content_lock.changed_since_shown(db, a.id),
            # "open": saving material now pauses the students' uploads (services/upload_pause.py)
            "student_uploads": upload_pause.state(a),
            "items": mat.review_status(db, a.id),
            "documents": [{"id": str(d.id), "kind": d.kind, "filename": d.filename, "approved": d.approved,
                           "version": d.version, "index_status": d.index_status}
                          for d in db.query(m.Document).filter_by(assessment_id=a.id)]}


class TermIn(RequestBody):
    """Both are required; null: none."""
    academic_year: Optional[str]
    semester: Optional[str]


@router.patch("/assessments/{assessment_id}/term")
def set_term(assessment_id: str, body: TermIn, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """The owner's; it decides which course plans cover the assessment."""
    try:
        a = terms.set_of_assessment(db, _a(db, who, assessment_id, MANAGE), who.actor, body.academic_year, body.semester)
    except terms.TermError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return terms.of(a)


# Uploads run in worker threads, so reading a slow document does not block other requests. Uploads of one kind to one
# assessment go one at a time: two identical ones at once would otherwise both miss the duplicate check and one would
# fail. Never wider than that: a material upload may wait here for the assessment row while an approval indexes
# (content_lock.hold), and a student's sheet must wait for neither that nor another assessment.
_upload_locks: WeakValueDictionary = WeakValueDictionary()  # (kind, assessment id) -> lock, gone when nobody uses it
_upload_locks_guard = threading.Lock()  # only for the lookup, never while waiting


@contextmanager
def _upload_lock(kind: str, assessment_id):
    """`kind`: "material" or "sheet", which share no duplicate check, so neither waits for the other; or "share", for
    copying approved material to the one-sheet tool."""
    key = (kind, _u(assessment_id))
    with _upload_locks_guard:
        lock = _upload_locks.setdefault(key, threading.Lock())
    with lock:
        yield


@router.post("/assessments/{assessment_id}/documents", status_code=201)
def upload_document(assessment_id: str, kind: str = Form(...), file: UploadFile = File(...),
                          db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    content = file.file.read()
    with _upload_lock("material", assessment_id):
        out = _wrap(mat.add_document, db, _a(db, who, assessment_id, MANAGE), kind, file.filename or "upload", content, who.actor)
        db.commit()
    return out


@router.patch("/assessments/{assessment_id}/subquestions/{subquestion_id}")
def edit_subquestion(assessment_id: str, subquestion_id: str, body: SubQuestionPatch, db: Session = Depends(get_db),
                     who: Caller = Depends(access.staff)):
    a = _a(db, who, assessment_id, MANAGE)
    sq = db.get(m.SubQuestion, _u(subquestion_id))
    if sq is None or sq.question.assessment_id != a.id:
        raise HTTPException(404, "Subquestion not found")
    changed = _wrap(mat.edit_subquestion, db, sq, text=body.text, max_marks=body.max_marks, model_answer=body.model_answer,
                    criteria=[c.model_dump() for c in body.criteria] if body.criteria is not None else None, actor=who.actor,
                    marks_reason=body.marks_reason)
    db.commit()
    return {"ok": True, "changed": changed}  # an unchanged save keeps the approval, and students' access with it


@router.post("/assessments/{assessment_id}/approve")
def approve(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """Safe to repeat. 503: the database was busy, nothing was approved."""
    a = _a(db, who, assessment_id, MANAGE)
    try:
        out, ref_texts = _wrap(mat.approve_assessment, db, a, who.actor)
        db.commit()
    except OperationalError as exc:
        db.rollback()
        if not is_busy(exc):
            raise
        logger.warning("Approval of %s gave up waiting for the database", assessment_id)
        raise HTTPException(503, "Another change is being saved and took too long. Nothing was approved: approve again in a "
                                 "moment.", headers={"Retry-After": "5"}) from None
    try:
        with _upload_lock("share", assessment_id):
            mat.share_approved_material(db, a.id, ref_texts)
    except Exception:  # the approval stands: only the older one-sheet tool lacks the newest text until the next one
        logger.exception("Approved material of %s could not be shared with the one-sheet tool", assessment_id)
    return out


# ---------- submissions ----------
@router.post("/assessments/{assessment_id}/submissions", status_code=201)
def upload_submission(assessment_id: str, roll_no: str = Form(...), student_name: str = Form(""),
                            file: UploadFile = File(...), answers_current_questions: bool = Form(False),
                            db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """`answers_current_questions`: confirms that the sheet was written for the questions as they are now. Without it,
    409 if they were changed after students had seen them."""
    content = file.file.read()
    with _upload_lock("sheet", assessment_id):
        out = _wrap(subs.upload_submission, db, _a(db, who, assessment_id, MANAGE), roll_no=roll_no, student_name=student_name,
                    filename=file.filename or "upload", content=content, actor=who.actor, submitted_by=who.user.id,
                    answers_current_questions=answers_current_questions)
        db.commit()
    return out



def _bg_process_and_evaluate(submission_id, actor, do_eval: bool, mode: str = subs.ADD) -> None:
    """Process a submission already claimed with claim_reading(), which gave `mode`; on an unexpected error, release
    the claim as FAILED so faculty can retry."""
    try:
        with new_session() as db:
            subs.run_claimed_processing(db, submission_id, actor=actor, mode=mode)
            db.commit()
            status = db.get(m.Submission, submission_id).status

        # OCR extraction must stop for mandatory faculty review.
        # Evaluation happens through the separate /evaluate endpoint
        # after the faculty confirms the extracted answers.
        if do_eval and status == "NEEDS_REVIEW":
            logger.info(
                "Submission %s is awaiting faculty OCR review; "
                "automatic evaluation was intentionally deferred.",
                submission_id,
            )

    except Exception:
        logger.exception(
            "Background processing failed for %s", submission_id
        )
        with new_session() as db:  # the claim is ours: release it so faculty can retry
            s = db.get(m.Submission, submission_id)
            if s and s.status == "PROCESSING":
                s.status = "FAILED"
                s.error = "Processing failed unexpectedly; retry."
                db.commit()


@router.post("/submissions/{submission_id}/process", status_code=202)
def process(submission_id: str, bg: BackgroundTasks, evaluate: bool = Query(True), force: bool = Query(False),
            sync: bool = Query(False), db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    sub = _sub(db, who, submission_id, GRADE)
    # Claim now (atomically) and commit before scheduling: a refusal (409 being evaluated / already being processed /
    # already reviewed / waiting for approval) reaches the client, and no background task exists for a refused request.
    try:
        mode = _wrap(subs.claim_reading, db, sub.id, force=force)
    except HTTPException:
        db.rollback()  # a claim refused after its update (a review was found) must not be committed
        raise
    if mode:
        db.commit()
    if sync:
        if mode:
            _bg_process_and_evaluate(sub.id, who.actor, evaluate, mode)
        db.expire_all()
        return read_models.submission_view(db, _sub(db, who, submission_id, VIEW), include_responses=False)
    if not mode:
        return {"status": sub.status, "skipped": True,
                "note": "Already extracted; nothing was scheduled. Use force=true to extract the sheet again."}
    bg.add_task(_bg_process_and_evaluate, sub.id, who.actor, evaluate, mode)
    return {"status": "ACCEPTED", "note": "poll GET /submissions/{id} for status"}

@router.post("/submissions/{submission_id}/confirm-ocr")
def confirm_ocr(
    submission_id: str,
    db: Session = Depends(get_db),
    who: Caller = Depends(access.staff),
):
    sub = _sub(db, who, submission_id, GRADE)
    _wrap(subs.confirm_ocr_review, db, sub.id, who.actor)
    db.commit()
    return {"confirmed": True, "submission_id": str(sub.id)}
@router.post("/submissions/{submission_id}/evaluate", status_code=202)
def evaluate(submission_id: str, bg: BackgroundTasks, force: bool = Query(False), sync: bool = Query(False),
             db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    sub = _sub(db, who, submission_id, GRADE)
    if sync:
        return _wrap(subs.evaluate_submission, new_session, sub.id, force=force, actor=who.actor)
    # Claim now (atomically): a refusal (422 not ready / 409 already running) reaches the client, and a
    # second request can never schedule a duplicate run. The background task releases the claim when done.
    _wrap(subs.claim_evaluation, db, sub.id)
    db.commit()
    bg.add_task(subs.run_claimed_evaluation, new_session, sub.id, force=force, actor=who.actor)
    return {"status": "ACCEPTED"}


@router.get("/submissions/{submission_id}")
def get_submission(submission_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    return read_models.submission_view(db, _sub(db, who, submission_id, VIEW))


def _stored_sheet(sub: m.Submission) -> bytes:
    try:
        return photo_metadata.clean(storage.read(sub.storage_path))  # sheets from before December 2026 still have it
    except FileNotFoundError:
        raise HTTPException(404, subs.MISSING_FILE_ERROR)
    except ValueError:
        raise HTTPException(422, "Answer sheet storage path is invalid.")


@router.get("/submissions/{submission_id}/page/{page}")
def get_page(submission_id: str, page: int, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    sub = _sub(db, who, submission_id, VIEW)
    content = _stored_sheet(sub)
    ext = extension(sub.filename)
    if ext == ".docx":
        raise HTTPException(404, "A Word document has no page pictures. Download the original instead.")
    if page < 1 or (page > 1 and ext != ".pdf"):
        raise HTTPException(404, "Page not found")
    if ext == ".pdf":
        try:  # this page only: a sheet of 30 pages is looked at page by page
            pages = render_pdf_pages(content, scale=1.5, timeout=document_sandbox.PAGE_VIEW_TIMEOUT_SECONDS, only=(page,))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if not pages:
            raise HTTPException(404, "Page not found")
        if not pages[0]:
            raise HTTPException(422, f"Page {page} of this PDF is damaged and cannot be shown. Download the original instead.")
        return Response(pages[0], media_type="image/png")
    return Response(content, media_type=subs.ALLOWED.get(ext, "image/jpeg"))


@router.get("/submissions/{submission_id}/file")
def get_original(submission_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """The answer sheet as it was uploaded, without the camera's metadata (place, time, device), always as a download: never opened as a page of this site."""
    sub = _sub(db, who, submission_id, VIEW)
    content = _stored_sheet(sub)
    ext = extension(sub.filename)
    return Response(content, media_type=subs.ALLOWED.get(ext, "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="answer-sheet-{sub.id}{ext if ext in subs.ALLOWED else ""}"',
                             "X-Content-Type-Options": "nosniff"})


@router.patch("/responses/{response_id}/text")
def correct_text(response_id: str, body: TextPatch, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    _wrap(subs.correct_response_text, db, _response(db, who, response_id, GRADE).id, body.text, who.actor)
    db.commit()
    return {"ok": True, "note": "re-run evaluation for this submission with force=true"}


@router.post("/responses/{response_id}/review")
def review(response_id: str, body: ReviewIn, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    rid = _response(db, who, response_id, GRADE).id
    _wrap(review_service.record_review, db, rid, reviewer=who.actor, action=body.action,
          final_marks=body.final_marks, comment=body.comment, max_marks=body.max_marks, ai_marks=body.ai_marks,
          shown_texts=body.texts_version)
    db.commit()
    return read_models.response_view(db, db.get(m.StudentResponse, rid))


@router.post("/submissions/{submission_id}/publish")
def publish(submission_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    """Publish, or publish again after an unpublish (recorded as result.republished)."""
    _wrap(review_service.publish_result, db, _sub(db, who, submission_id, PUBLISH).id, reviewer=who.actor)
    db.commit()
    return {"published": True}


class UnpublishIn(RequestBody):
    reason: str = Field(min_length=1, max_length=review_service.UNPUBLISH_REASON_MAX)  # internal: the audit log
    message: str  # the student reads it


@router.post("/submissions/{submission_id}/unpublish")
def unpublish(submission_id: str, body: UnpublishIn, db: Session = Depends(get_db),
              who: Caller = Depends(access.staff)):
    """Withdraw a published result for a correction. Owners only, not graders who may publish. The student gets a notice
    with the message and sees no result until it is published again; reviews and marks are kept."""
    _wrap(review_service.unpublish_result, db, _sub(db, who, submission_id, MANAGE).id, reviewer=who.actor,
          reason=body.reason, message=body.message)
    db.commit()
    return {"published": False}


@router.get("/assessments/{assessment_id}/dashboard")
def get_dashboard(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    return read_models.dashboard(db, _a(db, who, assessment_id, VIEW))


@router.get("/assessments/{assessment_id}/audit")
def get_audit(assessment_id: str, limit: int = Query(200, le=1000), db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    rows = audit.for_assessment(db, _a(db, who, assessment_id, VIEW).id, limit)
    return [{"at": upload_pause.aware(r.created_at), "actor": r.actor, "actor_user_id": str(r.actor_user_id) if r.actor_user_id else None,
             "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "payload": r.payload} for r in rows]


# ---------- members ----------
class MemberIn(RequestBody):
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(pattern="^(owner|grader)$")
    can_publish: bool = False


def _member_view(member: m.AssessmentMember, user: m.User) -> dict:
    return {"user_id": str(user.id), "name": user.name, "email": user.email, "role": member.role,
            "can_publish": access.allows(member, PUBLISH), "is_active": user.is_active}


def _for_members(db: Session, who: Caller, assessment_id: str, action: str) -> m.Assessment:
    """Admins manage every assessment's members; members see them; owners change graders."""
    if who.role == "admin":
        a = db.get(m.Assessment, _u(assessment_id))
        if a is None:
            raise HTTPException(404, "Assessment not found")
        return a
    return _a(db, who, assessment_id, action)


# ---------- students: roster and what they see (services/student_portal.py) ----------
class RosterEntry(RequestBody):
    roll_no: str = Field(min_length=1, max_length=50)
    name: str = Field(default="", max_length=200)


class RosterIn(RequestBody):
    students: List[RosterEntry] = Field(min_length=1, max_length=portal.ROSTER_BATCH_LIMIT)


class StudentAccessIn(RequestBody):
    instructions: Optional[str] = Field(default=None, max_length=portal.INSTRUCTIONS_LIMIT)
    questions_visible: Optional[bool] = None
    student_uploads_open: Optional[bool] = None
    uploads_close_at: Optional[datetime] = None  # null clears the deadline
    hide_reason: Optional[str] = None  # needed to hide questions that students see; they read it

    @field_validator("questions_visible", "student_uploads_open")
    @classmethod
    def _on_or_off(cls, value):  # called only for a field that was sent: null used to turn the setting off
        if value is None:
            raise ValueError("must be true or false")
        return value


class RemovalIn(RequestBody):
    reason: str = ""  # the student reads it


def _portal(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (content_lock.PublishedContentLockedError, replacements.ReplacementConflict) as exc:
        raise HTTPException(409, str(exc))
    except (portal.StudentPortalError, notices.ReasonError, instructions.InstructionsError, replacements.ReplacementError) as exc:
        raise HTTPException(422, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@router.get("/assessments/{assessment_id}/students")
def list_roster(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Students assigned this assessment: on the roster, or with a submission in it."""
    return portal.roster_view(db, _a(db, who, assessment_id, VIEW))


@router.post("/assessments/{assessment_id}/students")
def add_roster(assessment_id: str, body: RosterIn, db: Session = Depends(get_db),
               who: Caller = Depends(access.faculty)):
    a = _a(db, who, assessment_id, MANAGE)
    out = _portal(portal.add_to_roster, db, a, who.actor, [e.model_dump() for e in body.students])
    db.commit()
    return out


@router.delete("/assessments/{assessment_id}/students/{roll_no}")
def remove_roster(assessment_id: str, roll_no: str, body: Optional[RemovalIn] = None, db: Session = Depends(get_db),
                  who: Caller = Depends(access.faculty)):
    """Owners only, with a reason the student reads. An answer sheet, its marks and its result stay."""
    a = _a(db, who, assessment_id, MANAGE)
    _portal(portal.remove_from_roster, db, a, who.actor, roll_no, body.reason if body else None)
    db.commit()
    return {"removed": True}


@router.get("/assessments/{assessment_id}/student-access")
def get_student_access(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return portal.access_view(_a(db, who, assessment_id, VIEW))


@router.patch("/assessments/{assessment_id}/student-access")
def set_student_access(assessment_id: str, body: StudentAccessIn, db: Session = Depends(get_db),
                       who: Caller = Depends(access.faculty)):
    """What students on the roster see and may do. Owners only. Fields left out are unchanged."""
    a = _a(db, who, assessment_id, MANAGE)
    out = _portal(portal.update_access, db, a, who.actor, body.model_dump(exclude_unset=True))
    db.commit()
    return out


class InstructionCorrectionIn(RequestBody):
    instructions: str = Field(max_length=portal.INSTRUCTIONS_LIMIT)
    reason: str = ""  # students read it
    # Required, so that the owner decides: may students who have answered send a new sheet, and until when? null: no.
    replacements_until: Optional[datetime]


@router.get("/assessments/{assessment_id}/instructions")
def instruction_history(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Every version of the instructions, oldest first, for the members."""
    return instructions.history(db, _a(db, who, assessment_id, VIEW))


@router.post("/assessments/{assessment_id}/instructions/corrections")
def correct_instructions(assessment_id: str, body: InstructionCorrectionIn, db: Session = Depends(get_db),
                         who: Caller = Depends(access.faculty)):
    """Owners only: change instructions that are locked, for a reason. Every assigned student is told, with both texts."""
    a = _a(db, who, assessment_id, MANAGE)
    out = _portal(instructions.correct, db, a, who.actor, body.instructions, body.reason, body.replacements_until)
    db.commit()
    return {"versions": instructions.history(db, a), "replacements": out}


class ReplacementIn(RequestBody):
    reason: str = ""  # the student reads it
    closes_at: datetime
    requested: bool = False  # faculty ask for a new sheet, rather than allow one


class ReplacementWithdrawalIn(RequestBody):
    reason: str = ""


@router.post("/assessments/{assessment_id}/students/{roll_no}/replacement", status_code=201)
def permit_replacement(assessment_id: str, roll_no: str, body: ReplacementIn, db: Session = Depends(get_db),
                       who: Caller = Depends(access.faculty)):
    """Owners only: one new answer sheet for a student who already has one, until `closes_at`. The first sheet is kept."""
    a = _a(db, who, assessment_id, MANAGE)
    _portal(replacements.permit, db, a, who.actor, roll_no, reason=body.reason, closes_at=body.closes_at, requested=body.requested)
    db.commit()
    return portal.roster_view(db, a)


@router.delete("/assessments/{assessment_id}/students/{roll_no}/replacement")
def withdraw_replacement(assessment_id: str, roll_no: str, body: Optional[ReplacementWithdrawalIn] = None,
                         db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Owners only: end a permission that was not used."""
    a = _a(db, who, assessment_id, MANAGE)
    _portal(replacements.withdraw, db, a, who.actor, roll_no, body.reason if body else "")
    db.commit()
    return portal.roster_view(db, a)


@router.get("/assessments/{assessment_id}/members")
def list_members(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.staff)):
    a = _for_members(db, who, assessment_id, VIEW)
    rows = (db.query(m.AssessmentMember, m.User).join(m.User, m.User.id == m.AssessmentMember.user_id)
            .filter(m.AssessmentMember.assessment_id == a.id).order_by(m.AssessmentMember.created_at))
    return [_member_view(member, user) for member, user in rows]


@router.post("/assessments/{assessment_id}/members")
def set_member(assessment_id: str, body: MemberIn, db: Session = Depends(get_db),
               who: Caller = Depends(access.staff)):
    """Add a member or change their role. Admins: any role, on any assessment, including assigning the owner of an
    existing one. Owners: graders only. Only an owner grants a grader the right to publish; an admin may only revoke
    it. Left out, `can_publish` keeps its current value for an existing grader (False for a new one)."""
    a = _for_members(db, who, assessment_id, MANAGE)
    is_admin = who.role == "admin"
    user = db.query(m.User).filter_by(email=accounts.normalize_email(body.email)).first()
    if user is None or user.role != "faculty" or not user.is_active:
        raise HTTPException(422, "No active faculty account has this email.")
    existing = db.query(m.AssessmentMember).filter_by(assessment_id=a.id, user_id=user.id).first()
    if not is_admin and (body.role == "owner" or (existing is not None and existing.role == "owner")):
        raise HTTPException(403, "Only an admin assigns or changes owners.")
    if body.role == "owner":
        can_publish = True
    elif "can_publish" in body.model_fields_set:
        can_publish = body.can_publish
    else:  # keep a grader's current right; an owner made a grader starts without it
        can_publish = existing is not None and existing.role == "grader" and existing.can_publish
    granted = can_publish and not (existing is not None and existing.role == "grader" and existing.can_publish)
    if body.role == "grader" and granted and is_admin:
        raise HTTPException(403, "Only an owner of this assessment grants a grader the right to publish.")
    before = None if existing is None else {"role": existing.role, "can_publish": existing.can_publish}
    if existing is None:
        existing = m.AssessmentMember(assessment_id=a.id, user_id=user.id, role=body.role, can_publish=can_publish,
                                      added_by=who.user.id)
        db.add(existing)
    else:
        existing.role, existing.can_publish = body.role, can_publish
    audit.log(db, who.actor, "member.added" if before is None else "member.changed", "assessment", a.id,
              {"user_id": str(user.id), "role": body.role, "can_publish": can_publish, "before": before})
    try:
        db.commit()
    except IntegrityError:  # the same person added by two requests at once: the unique index keeps one row
        db.rollback()
        raise HTTPException(409, "This member was changed at the same moment; reload and try again.")
    return _member_view(existing, user)


@router.delete("/assessments/{assessment_id}/members/{user_id}")
def remove_member(assessment_id: str, user_id: str, db: Session = Depends(get_db),
                  who: Caller = Depends(access.staff)):
    a = _for_members(db, who, assessment_id, MANAGE)
    member = db.query(m.AssessmentMember).filter_by(assessment_id=a.id, user_id=_u(user_id)).first()
    if member is None:
        raise HTTPException(404, "Member not found")
    if who.role != "admin" and member.role == "owner":
        raise HTTPException(403, "Only an admin removes owners.")
    db.delete(member)
    audit.log(db, who.actor, "member.removed", "assessment", a.id,
              {"user_id": str(member.user_id), "role": member.role, "can_publish": member.can_publish})
    db.commit()
    return {"removed": True}


# ---------- student ----------
@router.get("/students/me/results")
def my_results(db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    """Only PUBLISHED (faculty-finalised) results, with final marks -- never AI-proposed marks. A student account sees
    the record linked to it at registration, never one named in the request."""
    st = db.query(m.Student).filter_by(user_id=who.user.id).first()
    if st is None:
        return []
    mine = m.Submission.student_id == st.id
    results, comments = review_service.published_results(db, mine, replaced_too=True), review_service.published_comments(db, mine)
    titles = dict(db.execute(select(m.Assessment.id, m.Assessment.title)
                             .where(m.Assessment.id.in_({r.submission.assessment_id for r in results}))).all())
    out = []
    for r in results:
        questions = [{"subquestion": a.question.full_id, "question_text": a.question.text,
                      "final_marks": a.final_marks,  # as published, even if a check now finds the review outdated
                      "max_marks": a.max_marks, "comment": comments.get(a.response_id, ""),
                      "criteria": [{"description": c.description, "max_marks": c.max_marks}
                                   for c in (a.question.rubric.criteria if a.question.rubric else [])]} for a in r.answers]
        out.append({"assessment": titles[r.submission.assessment_id], "final_total": r.final_total, "max_total": r.max_total,
                    "questions": sorted(questions, key=lambda q: q["subquestion"])})
    return out
