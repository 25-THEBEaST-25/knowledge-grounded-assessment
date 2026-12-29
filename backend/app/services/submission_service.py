"""Student answer-sheet processing: validate -> OCR (existing PaddleOCR pipeline) -> segment/map
to the approved subquestions -> question-wise StudentResponse rows with OCR/mapping confidence,
page+bbox references, and review flags. Uncertain extraction is never treated as reliable."""
import hashlib
import unicodedata
import logging
from typing import Callable, Dict, List, Optional

from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import answer_sheet, audit, content_lock, docx_utils, instructions, orchestrator, pdf_utils, policy, replacements, review_service, storage
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.app.services.materials_service import max_upload_bytes
from backend.app.services.ocr_service import InvalidImageError, OCRResult, OCRUnavailableError, extract_text, check_image
from backend.app.services.answer_mapping import AnswerSheetMapper, MappedAnswer
from backend.app.services.answer_sheet import SheetReading, extension

logger = logging.getLogger(__name__)

ALLOWED = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
           ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
_MAGIC = {".pdf": b"%PDF", ".png": b"\x89PNG", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8", ".docx": b"PK\x03\x04"}


class SubmissionError(ValueError):
    pass


class ReviewedSubmissionError(SubmissionError):
    """Re-extraction refused because faculty have already reviewed answers on this submission."""


REVIEWED_REPROCESS_ERROR = ("Cannot reprocess: faculty have already reviewed answers on this submission. "
                            "Its extracted answers, reviews and marks were kept unchanged. To change an answer, "
                            "correct its text on the review page, re-confirm the OCR and evaluate again.")


class SubmissionBusyError(SubmissionError):
    """Refused because another operation holds or just changed the submission (the API answers 409)."""


class EvaluationInProgressError(SubmissionBusyError):
    """Refused because an evaluation of the submission is running."""


class ProcessingInProgressError(SubmissionBusyError):
    """Refused because the answer sheet is being processed (OCR + segmentation)."""


class WaitingForApprovalError(SubmissionBusyError):
    """Refused because the materials wait for (re-)approval: an unapproved answer would not be stored."""


EVALUATING = "EVALUATING"
PROCESSING = "PROCESSING"
APPROVED = "MATERIALS_APPROVED"
_NOT_CLAIMABLE = ("UPLOADED", PROCESSING, "FAILED", EVALUATING)
PROCESS_DURING_EVALUATION_ERROR = (
    "Not processed: this submission is being evaluated right now, and processing the answer sheet again would "
    "replace the answers being marked. Nothing was changed. Wait until the evaluation finishes (status no longer "
    "EVALUATING) and check its results on the review page. To extract the sheet again after that, process it "
    "with force (refused once any answer has been reviewed).")
PROCESSING_ALREADY_RUNNING_ERROR = (
    "This answer sheet is already being processed. Nothing new was started. Wait until processing finishes "
    "(status no longer PROCESSING), then review the extracted answers and confirm the OCR.")
def _evaluation_waits_error(waiting: List[str]) -> str:
    return (f"Not evaluated: {', '.join(waiting)} was changed and is waiting for approval. Nothing was changed, and earlier AI "
            "marks were kept. Approve the assessment, then evaluate again.")


WAITING_FOR_APPROVAL_ERROR = (
    "The answer sheet was not read: the assessment's materials are waiting for approval. The sheet and every answer "
    "already stored were kept. Approve the assessment, then process the sheet again.")
CLAIM_LOST_ERROR = ("This reading of the answer sheet was discarded: the sheet was released or processed again "
                    "meanwhile. The stored answers were not changed.")
CORRECTION_DURING_PROCESSING_ERROR = (
    "This answer was not changed: the answer sheet is being processed again right now, which replaces every "
    "extracted answer. Wait until processing finishes, then correct the new text if needed and confirm the OCR.")
CORRECTION_DURING_EVALUATION_ERROR = (
    "This answer was not changed: the submission is being evaluated right now. Wait until the evaluation "
    "finishes (status no longer EVALUATING), then save the correction again, re-confirm the OCR and evaluate.")
EVALUATION_ALREADY_RUNNING_ERROR = ("An evaluation of this submission is already running. Wait for it to "
                                    "finish; its results will appear on the review page.")


class QuestionsChangedError(SubmissionError):
    """The sheet may answer questions that were corrected since (the API answers 409)."""


NOT_APPROVED_ERROR = "Assessment materials must be approved by faculty before accepting submissions."


def upload_submission(db: Session, assessment: m.Assessment, *, roll_no: str, student_name: str, filename: str,
                      content: bytes, actor: str, submitted_by=None, answers_current_questions: bool = False) -> Dict:
    """`submitted_by`: the account uploading (stored on a new submission, not on a duplicate).
    `answers_current_questions`: the uploader says so; needed only if students were ever shown other questions."""
    if assessment.status != APPROVED:
        raise SubmissionError(NOT_APPROVED_ERROR)
    ext = extension(filename)
    if ext not in ALLOWED:
        raise SubmissionError(f"Unsupported file type {ext or filename!r}. Allowed: {', '.join(sorted(ALLOWED))}")
    if not content:
        raise SubmissionError("Uploaded file is empty.")
    if len(content) > max_upload_bytes():
        raise SubmissionError("File exceeds the upload size limit.")
    if not content.startswith(_MAGIC[ext]):
        raise SubmissionError("File content does not match its extension.")
    try:  # a student may be able to upload only once: a file that can never be read is refused now, not later
        if ext == ".docx":  # any ZIP file starts the same way
            docx_utils.check(content)
        elif ext == ".pdf":
            pdf_utils.check(content)
        else:
            check_image(content)
    except ValueError as exc:
        raise SubmissionError(str(exc)) from exc
    if not roll_no.strip():
        raise SubmissionError("roll_no is required.")
    for label, value, limit in (("Roll number", roll_no.strip(), 50), ("Student name", student_name.strip(), 200),
                                ("File name", filename, 500)):  # the column sizes in db/models.py
        if len(value) > limit:
            raise SubmissionError(f"{label} is too long (at most {limit} characters).")
    for label, value in (("Roll number", roll_no), ("Student name", student_name)):
        if any(unicodedata.category(ch) == "Cc" for ch in value.strip()):  # a NUL made PostgreSQL fail with a 500
            raise SubmissionError(f"{label} contains a control character.")
    # Case-insensitive: r001 is the student already on record as R001, whose roll_no keeps its first form.
    student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no)).first()
    if student is None:
        student = _new_student(db, roll_no.strip(), student_name.strip() or roll_no.strip())
    sha = hashlib.sha256(content).hexdigest()
    dup = db.query(m.Submission).filter_by(assessment_id=assessment.id, student_id=student.id, file_sha256=sha).first()
    if dup:  # same student re-uploading the same file: idempotent
        restored = False
        try:
            if not storage.exists(dup.storage_path):  # same SHA-256 => identical bytes: put the lost file back
                storage.restore(dup.storage_path, content)
                restored = True
        except (OSError, ValueError) as exc:
            logger.exception("Could not restore stored answer sheet for submission %s", dup.id)
            raise SubmissionError(f"The stored copy of this answer sheet is missing and could not be restored "
                                  f"({type(exc).__name__}). Nothing was changed; try again.") from exc
        if restored:
            audit.log(db, actor, "submission.file_restored", "submission", dup.id, {"roll_no": roll_no, "filename": dup.filename})
        return {"submission_id": str(dup.id), "duplicate": True, "status": dup.status, "restored": restored}
    # From here the questions are answered (content_lock). An edit under way finishes first, and returned the materials
    # to DRAFT: this sheet did not answer the edited questions.
    content_lock.hold(db, assessment.id)
    db.refresh(assessment)
    if assessment.status != "MATERIALS_APPROVED":
        raise SubmissionError(NOT_APPROVED_ERROR)
    confirmed = {}
    if content_lock.changed_since_shown(db, assessment.id):
        if not answers_current_questions:
            raise QuestionsChangedError(
                "The questions were changed after students had seen them. Nothing was uploaded. Check that this answer "
                "sheet was written for the questions as they are now, and confirm it with the upload. A sheet written "
                "for the earlier questions belongs in a separate assessment.")
        confirmed = {"answers_current_questions": True}
    permission = replacements.allowed(db, assessment.id, student)  # a second sheet needs one
    sub = m.Submission(assessment_id=assessment.id, student_id=student.id, filename=filename, file_sha256=sha,
                       submitted_by_user_id=submitted_by, storage_path=storage.path_for(f"submissions/{assessment.id}", sha, filename),
                       task=instructions.task_now(db, assessment, by_student=submitted_by is not None
                                                  and submitted_by == student.user_id))
    db.add(sub)
    db.flush()
    audit.log(db, actor, "submission.uploaded", "submission", sub.id,
              {"roll_no": roll_no, "filename": filename, **confirmed})
    if permission is not None:
        replacements.use(db, permission, sub, actor, student.roll_no)
    db.flush()
    storage.save(f"submissions/{assessment.id}", sha, filename, content)  # last: a failure above leaves no file
    return {"submission_id": str(sub.id), "duplicate": False, "status": sub.status}


MISSING_FILE_ERROR = ("Answer sheet file is missing from storage. Re-upload the same file for this roll number "
                      "to restore it, then process again.")


def _new_student(db: Session, roll_no: str, name: str) -> m.Student:
    """Add the student, or return the one that an upload to another assessment added at the same moment: the unique
    index decides (the insert waits for the other transaction), and the loser goes on with the winner's row."""
    insert = postgresql.insert if db.get_bind().dialect.name == "postgresql" else sqlite.insert
    key = m.roll_key(roll_no)
    db.execute(insert(m.Student).values(roll_no=roll_no, roll_key=key, name=name).on_conflict_do_nothing())
    return db.query(m.Student).filter_by(roll_key=key).one()


def _pages(sub: m.Submission, content: bytes) -> List[bytes]:
    return answer_sheet.page_images(sub.filename, content)


def _read(sub: m.Submission, content: bytes, ocr_fn: Callable[[bytes], OCRResult]) -> SheetReading:
    if extension(sub.filename) == ".docx":
        return answer_sheet.read_docx(content, ocr_fn)
    return answer_sheet.read_pages(_pages(sub, content), ocr_fn, content if extension(sub.filename) == ".pdf" else None)


def _will_reextract(sub: m.Submission, force: bool) -> bool:
    return force or sub.status in ("UPLOADED", "FAILED")


def _has_reviews(db: Session, submission_id) -> bool:
    return (db.query(m.HumanReview).join(m.StudentResponse)
            .filter(m.StudentResponse.submission_id == submission_id).count()) > 0


def _refuse_if_busy(status: str) -> None:
    if status == EVALUATING:
        raise EvaluationInProgressError(PROCESS_DURING_EVALUATION_ERROR)
    if status == PROCESSING:
        raise ProcessingInProgressError(PROCESSING_ALREADY_RUNNING_ERROR)


ADD, REPLACE = "add", "replace"  # what a reading may do with the answers already stored


def claim_processing(db: Session, submission_id, *, force: bool = False) -> bool:
    """claim_reading() for callers that only need to know whether the submission was claimed."""
    return claim_reading(db, submission_id, force=force) is not None


def claim_reading(db: Session, submission_id, *, force: bool = False) -> Optional[str]:
    """Atomically move the submission to PROCESSING before any work is scheduled; the caller commits a claim and must
    roll back on an exception. Returns what the reading may do, for run_claimed_processing():

    - None: nothing claimed, nothing to do (an unforced request on a sheet that has every answer);
    - ADD: store missing answers only. A first reading, an approved question without an answer, and every retry of a
      FAILED sheet, forced or not: the failure kept the stored answers, so the retry keeps them too;
    - REPLACE: a forced second reading, which also replaces uncorrected answers.

    A compare-and-set on the submission row, the row claim_evaluation(), correct_response_text(),
    confirm_ocr_review() and review_service.record_review() also write: it succeeds only if the status is still
    the one read here, so an evaluation that started in between makes it match nothing. Raises
    EvaluationInProgressError / ProcessingInProgressError / SubmissionBusyError (409), ReviewedSubmissionError (409)
    when a second reading would replace reviewed answers, or WaitingForApprovalError (409)."""
    sub = db.get(m.Submission, submission_id)
    if sub is None:
        raise SubmissionError("Submission not found.")
    observed = sub.status
    _refuse_if_busy(observed)  # fast refusal: a plain read never waits on another writer's lock (SQLite)
    if not _will_reextract(sub, force) and not review_service.missing_answers(db, sub.id):
        return None  # an unforced run on a completely extracted submission is a harmless skip
    mode = REPLACE if force and observed != "FAILED" else ADD
    won = db.execute(
        update(m.Submission)
        .where(m.Submission.id == sub.id, m.Submission.status == observed)
        .values(status=PROCESSING, error=None, ocr_review_confirmed=False)  # new text must be confirmed again
        .execution_options(synchronize_session=False)
    ).rowcount == 1
    db.refresh(sub)
    if not won:  # something committed between our read and our update: report what it was
        _refuse_if_busy(sub.status)
        if _has_reviews(db, sub.id):
            raise ReviewedSubmissionError(REVIEWED_REPROCESS_ERROR)
        raise SubmissionBusyError("The submission changed while processing was starting. Nothing was changed; "
                                  "reload the page and try again.")
    review_service.refuse_if_published(db, sub.id)  # the row is ours now: a published sheet is never re-extracted
    # Checked after the update: the row is now ours (PostgreSQL row lock / SQLite write lock), and a review
    # committed before it is visible to this new statement. A review arriving later sees PROCESSING and is refused.
    if mode == REPLACE and _has_reviews(db, sub.id):
        raise ReviewedSubmissionError(REVIEWED_REPROCESS_ERROR)
    if review_service.hold_assessment(db, sub.assessment_id) != APPROVED:
        raise WaitingForApprovalError(WAITING_FOR_APPROVAL_ERROR)
    return mode


def process_submission(db: Session, submission_id, *, ocr_fn: Callable[[bytes], OCRResult] = extract_text,
                       force: bool = False, actor: str = "system") -> Dict:
    """Claim and process in one transaction (caller commits). Idempotent: an already-extracted submission is
    left alone unless force=True, which is refused once faculty have reviewed any answer."""
    mode = claim_reading(db, submission_id, force=force)
    if mode is None:
        return {"status": db.get(m.Submission, submission_id).status, "skipped": True}
    return run_claimed_processing(db, submission_id, ocr_fn=ocr_fn, actor=actor, mode=mode)


def run_claimed_processing(db: Session, submission_id, *, ocr_fn: Callable[[bytes], OCRResult] = extract_text,
                           actor: str = "system", mode: str = ADD) -> Dict:
    """Read a submission claimed with claim_reading() and store its answers; the caller commits. Ends the claim:
    NEEDS_REVIEW on success, FAILED (with the reason) on a recorded failure. An unexpected exception leaves PROCESSING
    for the caller to mark FAILED after rolling back.

    The whole sheet is read first, while nothing is written or deleted. The answers are then stored in one step that
    holds the submission and the assessment, using the questions approved at that moment. So a failed, interrupted or
    outdated reading changes no stored answer."""
    sub = db.get(m.Submission, submission_id)
    if sub is None or sub.status != PROCESSING:
        raise SubmissionError("Processing was not claimed for this submission.")
    try:
        content = storage.read(sub.storage_path)
    except FileNotFoundError:
        return _reading_failed(db, sub, actor, MISSING_FILE_ERROR, "file_missing")
    except ValueError:
        return _reading_failed(db, sub, actor, "Answer sheet storage path is invalid.", "invalid_storage_path")
    try:
        sheet = _read(sub, content, ocr_fn)
    except (OCRUnavailableError, InvalidImageError, ValueError) as exc:
        return _reading_failed(db, sub, actor, str(exc)[:500])  # honest failure; retry later

    _hold_claim(db, sub)
    if review_service.hold_assessment(db, sub.assessment_id) != APPROVED:  # withdrawn since the claim
        return _reading_failed(db, sub, actor, WAITING_FOR_APPROVAL_ERROR, "waiting_for_approval")
    return _store_answers(db, sub, sheet, actor, mode)


def _hold_claim(db: Session, sub: m.Submission) -> None:
    """Take the submission row until commit, only while it is still PROCESSING."""
    held = db.execute(update(m.Submission).where(m.Submission.id == sub.id, m.Submission.status == PROCESSING)
                      .values(status=PROCESSING).execution_options(synchronize_session=False)).rowcount
    if held != 1:
        raise SubmissionBusyError(CLAIM_LOST_ERROR)


def _reading_failed(db: Session, sub: m.Submission, actor: str, error: str, reason: Optional[str] = None) -> Dict:
    _hold_claim(db, sub)
    sub.status, sub.error = "FAILED", error
    audit.log(db, actor, "submission.failed", "submission", sub.id, {"error": error, **({"reason": reason} if reason else {})})
    db.flush()
    return {"status": "FAILED", "error": error}


def _store_answers(db: Session, sub: m.Submission, sheet: SheetReading, actor: str, mode: str) -> Dict:
    """One answer row per approved question. The caller holds the submission and the assessment."""
    questions = list(db.scalars(select(m.SubQuestion).join(m.Question)
                                .where(m.Question.assessment_id == sub.assessment_id)
                                .execution_options(populate_existing=True)))
    # Every question's marker splits the text, approved or not: otherwise the text of an unapproved question would be
    # appended to the answer before it. Approved ones first: a sheet without any marker goes to the first.
    questions.sort(key=lambda sq: not sq.approved)
    approved = [sq for sq in questions if sq.approved]
    mapper = AnswerSheetMapper([sq.full_id for sq in questions])
    sheet.map_into(mapper)
    found = mapper.answers()

    stored = {r.subquestion_id: r for r in db.scalars(select(m.StudentResponse).where(m.StudentResponse.submission_id == sub.id)
                                                      .execution_options(populate_existing=True))}
    reviewed = set(db.scalars(select(m.HumanReview.response_id).join(m.StudentResponse)
                              .where(m.StudentResponse.submission_id == sub.id)))
    to_write, replaced = [], []
    for sq in approved:
        old, new = stored.get(sq.id), found.get(sq.full_id)
        if old is not None and _keeps(old, new, mode, old.id in reviewed):
            _flag_difference(old, new)
            continue
        if old is not None:
            replaced.append({"subquestion": sq.full_id, "text": old.text,
                             "ai_marks": review_service.response_marks(db, old)["ai_marks"]})
            db.delete(old)
        to_write.append((sq, new))
    db.flush()  # the deletions first: one row per question
    if replaced:
        audit.log(db, actor, "submission.answers_replaced", "submission", sub.id, {"answers": replaced})
    for sq, new in to_write:
        row = _new_response(sub, sq, new, sheet, mapper.regions_without_text(sq.full_id))
        if mapper.above_first_number:  # in no answer: faculty see it, the AI provider does not
            row.region_ref = {**row.region_ref, "above_first_number": mapper.above_first_number}
        db.add(row)

    sub.ocr_confidence = sheet.confidence()
    sub.ocr_review_confirmed = False  # already reset by the claim; kept so this transaction asserts it too
    sub.status = "NEEDS_REVIEW"
    db.flush()
    if db.scalar(select(m.AssessmentResult.id).where(m.AssessmentResult.submission_id == sub.id)):
        review_service.recompute_submission_result(db, sub.id)  # its totals follow the answers stored now
    audit.log(db, actor, "submission.extracted", "submission", sub.id,
              {"pages": len(sheet.parts), "reading": sheet.record(), "subquestions": len(approved), "written": [sq.full_id for sq, _ in to_write],
               "not_approved": sorted(sq.full_id for sq in questions if not sq.approved and sq.full_id in found)})
    db.flush()
    return {"status": sub.status, "responses": len(approved), "ocr_confidence": sub.ocr_confidence}


def _keeps(old: m.StudentResponse, new: Optional[MappedAnswer], mode: str, reviewed: bool) -> bool:
    """Whether a stored answer stays as it is. Never replaced: a faculty correction, a reviewed answer, and any answer
    by a reading that found nothing. An empty one is filled in by any reading that finds text."""
    if old.extraction_edited or reviewed or new is None:
        return True
    return mode == ADD and bool(old.text.strip())


def _flag_difference(old: m.StudentResponse, new: Optional[MappedAnswer]) -> None:
    """Tell faculty when the sheet no longer reads like the answer that was kept (a correction differs on purpose)."""
    if old.extraction_edited or (new.text if new else "") == old.text:
        return
    reason = "SHEET_READS_DIFFERENTLY" if new else "EARLIER_ANSWER_KEPT"
    old.needs_review = True
    if reason not in (old.review_reasons or []):
        old.review_reasons = [*(old.review_reasons or []), reason]


def _new_response(sub: m.Submission, sq: m.SubQuestion, a: Optional[MappedAnswer], sheet: SheetReading,
                  marker_only: List[Dict]) -> m.StudentResponse:
    """Whatever is uncertain about the sheet counts for each of its answers: writing that was not read may belong to any."""
    flags = sheet.flags()
    if a is None:
        found_number = ["NUMBER_WITHOUT_TEXT"] if marker_only else []
        return m.StudentResponse(submission_id=sub.id, subquestion_id=sq.id, text="", detected=False,
                                 region_ref={"regions": marker_only, "reading": sheet.record()},
                                 needs_review=True, review_reasons=["ANSWER_NOT_FOUND", *found_number, *flags])
    reasons = []
    if a.ocr_confidence < policy.ocr_flag_threshold():
        reasons.append("LOW_OCR_CONFIDENCE")
    if a.mapping_confidence < policy.review_threshold():
        reasons.append("UNCERTAIN_QUESTION_MAPPING")
    reasons += [*a.flags, *flags]
    return m.StudentResponse(submission_id=sub.id, subquestion_id=sq.id, text=a.text, detected=True,
                             ocr_confidence=a.ocr_confidence, mapping_confidence=a.mapping_confidence,
                             region_ref={"regions": a.regions, "reading": {**sheet.record(), "answer_flags": a.flags}},
                             needs_review=bool(reasons), review_reasons=reasons)


def _refuse_correction_if_busy(status: Optional[str]) -> None:
    if status == EVALUATING:
        raise EvaluationInProgressError(CORRECTION_DURING_EVALUATION_ERROR)
    if status == PROCESSING:
        raise ProcessingInProgressError(CORRECTION_DURING_PROCESSING_ERROR)


def correct_response_text(db: Session, response_id, text: str, actor: str) -> m.StudentResponse:
    """Review path for uncertain OCR: faculty fixes extracted text; original OCR is kept in the audit log."""
    r = db.get(m.StudentResponse, response_id)
    if r is None:
        raise SubmissionError("response not found")
    # Fast refusal: a plain read never waits on a running evaluation's write lock (SQLite).
    _refuse_correction_if_busy(db.scalar(select(m.Submission.status).where(m.Submission.id == r.submission_id)))
    # Authoritative check: compare-and-set on the submission row, the same row claim_evaluation() and
    # claim_processing() set. Whichever commits first wins: a correction resets the OCR confirmation, so a later
    # evaluation claim is refused; a committed claim makes this update match nothing, so the correction is refused
    # (a reprocess would delete the corrected answer, an evaluation would score the old text).
    unclaimed = db.execute(
        update(m.Submission)
        .where(m.Submission.id == r.submission_id, m.Submission.status.not_in((EVALUATING, PROCESSING)))
        .values(ocr_review_confirmed=False)
        .execution_options(synchronize_session=False)
    ).rowcount
    if unclaimed != 1:
        _refuse_correction_if_busy(db.scalar(select(m.Submission.status).where(m.Submission.id == r.submission_id)))
        raise SubmissionBusyError("The submission changed while saving the correction; reload and try again.")
    review_service.refuse_if_published(db, r.submission_id)

    audit.log(
        db,
        actor,
        "response.text_corrected",
        "student_response",
        r.id,
        {"previous_text": r.text},
    )
    r.text = text
    r.extraction_edited = True
    r.detected = bool(text.strip())

    plan = db.query(m.EvaluationPlan).filter_by(
        response_id=r.id, superseded=False
    ).first()
    if plan:
        plan.status = "PENDING"  # Changed text must be evaluated again.

    return r





_CONFIRMABLE = ("EXTRACTED", "NEEDS_REVIEW", "EVALUATED")


def _refuse_confirmation(status: str) -> None:
    if status == EVALUATING:
        raise EvaluationInProgressError("This submission is being evaluated right now. Wait for the evaluation "
                                        "to finish before confirming the OCR review.")
    if status == PROCESSING:
        raise ProcessingInProgressError("The answer sheet is being processed right now. Wait until processing "
                                        "finishes, then review the newly extracted answers and confirm the OCR.")
    if status not in _CONFIRMABLE:
        raise SubmissionError("Submission must be extracted before OCR review can be confirmed.")


def confirm_ocr_review(db: Session, submission_id, actor: str) -> m.Submission:
    """Record faculty confirmation that all extracted answers were reviewed."""
    sub = db.get(m.Submission, submission_id)
    if sub is None:
        raise SubmissionError("Submission not found.")
    _refuse_confirmation(sub.status)

    responses = db.query(m.StudentResponse).filter_by(
        submission_id=sub.id
    ).all()
    if not responses:
        raise SubmissionError("No extracted answers are available to review.")

    # Compare-and-set, like the claims: a reprocess or evaluation claimed after the read above makes this match
    # nothing, so a confirmation can never land on freshly extracted text nobody has looked at.
    confirmed = db.execute(
        update(m.Submission)
        .where(m.Submission.id == sub.id, m.Submission.status.in_(_CONFIRMABLE))
        .values(ocr_review_confirmed=True)
        .execution_options(synchronize_session=False)
    ).rowcount == 1
    db.refresh(sub)
    if not confirmed:
        _refuse_confirmation(sub.status)
        raise SubmissionBusyError("The submission changed while confirming; reload and try again.")
    review_service.refuse_if_published(db, sub.id)
    audit.log(
        db,
        actor,
        "submission.ocr_review_confirmed",
        "submission",
        sub.id,
        {"responses_reviewed": len(responses)},
    )
    return sub

def ensure_ready_for_evaluation(sub: Optional[m.Submission]) -> None:
    """Raise SubmissionError unless the submission is extracted and its OCR text is faculty-confirmed.
    Called by the API before scheduling background evaluation, so a refusal reaches the client."""
    if sub is None:
        raise SubmissionError("Submission not found.")
    if sub.status == PROCESSING:
        raise ProcessingInProgressError("Not evaluated: the answer sheet is being processed right now. Wait until "
                                        "processing finishes, review the extracted answers and confirm the OCR, "
                                        "then evaluate.")
    if sub.status in ("UPLOADED", "FAILED"):
        raise SubmissionError("Submission has not been extracted yet.")
    if not sub.ocr_review_confirmed:
        raise SubmissionError(
            "Faculty must review and confirm the extracted answers before evaluation."
        )


def claim_evaluation(db: Session, submission_id) -> None:
    """Atomically move a ready submission to EVALUATING; the caller commits. This is a compare-and-set on
    the submission row, so of two concurrent claims, or a claim and an OCR correction, exactly one wins.
    Raises SubmissionError (not ready), EvaluationInProgressError (a run already holds the claim) or
    WaitingForApprovalError (a question of this sheet was changed: evaluating now would only drop earlier AI marks)."""
    sub = db.get(m.Submission, submission_id)
    ensure_ready_for_evaluation(sub)
    if sub.status == EVALUATING:
        raise EvaluationInProgressError(EVALUATION_ALREADY_RUNNING_ERROR)
    won = db.execute(
        update(m.Submission)
        .where(m.Submission.id == sub.id, m.Submission.status.not_in(_NOT_CLAIMABLE),
               m.Submission.ocr_review_confirmed.is_(True))
        .values(status=EVALUATING)
        .execution_options(synchronize_session=False)
    ).rowcount == 1
    db.refresh(sub)
    if not won:  # something committed between our read and our update: report what it was
        ensure_ready_for_evaluation(sub)
        raise EvaluationInProgressError(EVALUATION_ALREADY_RUNNING_ERROR if sub.status == EVALUATING
                                        else "The submission changed while evaluation was starting; try again.")
    review_service.refuse_if_published(db, sub.id)  # the claim holds the row: publishing waits for it, or came first
    review_service.hold_assessment(db, sub.assessment_id)
    waiting = review_service.unapproved_questions(db, sub.id)
    if waiting:
        raise WaitingForApprovalError(_evaluation_waits_error(waiting))


def evaluate_submission(session_factory, submission_id, *, llm=None, force: bool = False, actor: str = "system") -> Dict:
    """Claim the submission, then evaluate every response (see run_claimed_evaluation)."""
    with session_factory() as db:
        claim_evaluation(db, submission_id)
        db.commit()
    return run_claimed_evaluation(session_factory, submission_id, llm=llm, force=force, actor=actor)


def run_claimed_evaluation(session_factory, submission_id, *, llm=None, force: bool = False,
                           actor: str = "system") -> Dict:
    """Evaluate every response of a submission already claimed with claim_evaluation(), committing per
    response so one failure never loses the rest. The claim is always released at the end, even on error."""
    outcome = {"evaluated": 0, "blocked": 0, "failed": 0, "skipped": 0, "stale": 0}
    provider_down = False
    try:
        with session_factory() as db:
            ids = [r.id for r in db.query(m.StudentResponse).filter_by(submission_id=submission_id)]
        for rid in ids:
            with session_factory() as db:
                try:
                    res = orchestrator.evaluate_response(db, rid, llm=llm, force=force, actor=actor)
                    db.commit()
                except orchestrator.StaleEvaluationError as exc:
                    db.rollback()  # never store a result for text that changed under the run
                    outcome["stale"] += 1
                    logger.warning("Discarded stale evaluation of response %s: %s", rid, exc)
                    audit.log(db, actor, "evaluation.discarded_stale", "student_response", rid, {"reason": str(exc)})
                    db.commit()
                    continue
                except Exception as exc:
                    db.rollback()
                    logger.exception("Evaluation of response %s failed", rid)
                    outcome["failed"] += 1
                    # Nothing of the run was stored: without this, faculty would see an answer that was never evaluated.
                    audit.log(db, actor, "evaluation.failed", "student_response", rid, {"error": type(exc).__name__})
                    flagged = db.get(m.StudentResponse, rid)
                    if "EVALUATION_CRASHED" not in (flagged.review_reasons or []):
                        flagged.needs_review = True
                        flagged.review_reasons = [*(flagged.review_reasons or []), "EVALUATION_CRASHED"]
                    db.commit()
                    continue
            key = {"ALREADY_EVALUATED": "skipped", "BLOCKED": "blocked", "FAILED": "failed"}.get(res["status"], "evaluated")
            outcome[key] += 1
            if res.get("provider_error") and not provider_down:
                # The provider already failed after its bounded retries: do not call it again for every remaining
                # answer (an outage or an exhausted quota would only multiply the failed calls). Those answers fail
                # at once, with the reason, and are evaluated again later.
                provider_down = True
                llm = _provider_down(res["provider_error"])
    finally:
        _release_evaluation(session_factory, submission_id)
    return outcome


def _provider_down(reason: str):
    def refuse(_prompt: str) -> str:
        raise GeminiUnavailableError(f"Not attempted: the AI provider failed earlier in this run ({reason[:200]}). "
                                     "Evaluate again later.")
    return refuse


def _release_evaluation(session_factory, submission_id) -> None:
    """End a run: recompute the result and leave EVALUATING. If the recompute fails, still release the
    claim so the submission stays correctable, then re-raise."""
    try:
        with session_factory() as db:
            # Compare-and-set: release only a claim this run still holds (recompute sets the real status).
            held = db.execute(update(m.Submission)
                              .where(m.Submission.id == submission_id, m.Submission.status == EVALUATING)
                              .values(status="NEEDS_REVIEW")
                              .execution_options(synchronize_session=False)).rowcount == 1
            if not held:  # only possible if the claim was released elsewhere (e.g. by another process's startup)
                logger.warning("Evaluation of submission %s ended without its claim; its status was left as is",
                               submission_id)
                return
            review_service.recompute_submission_result(db, submission_id)
            db.commit()
    except Exception:
        logger.exception("Could not recompute the result of submission %s; releasing its evaluation claim", submission_id)
        with session_factory() as db:
            db.execute(update(m.Submission)
                       .where(m.Submission.id == submission_id, m.Submission.status == EVALUATING)
                       .values(status="NEEDS_REVIEW"))
            db.commit()
        raise


def release_interrupted_evaluations(session_factory) -> int:
    """Called once at startup: a submission still EVALUATING was claimed by a run that died with the
    previous process (background tasks do not survive a restart). Release it so it can be corrected and
    evaluated again. Each answer is committed separately, so only the answer in flight was lost."""
    with session_factory() as db:
        stuck = db.query(m.Submission).filter_by(status=EVALUATING).all()
        for sub in stuck:
            res = db.query(m.AssessmentResult).filter_by(submission_id=sub.id).first()
            if res is not None and res.published:  # published marks are locked: release the claim, change nothing
                sub.status = "FINAL"
            else:
                sub.status = "NEEDS_REVIEW"  # recompute sets the real status
                review_service.recompute_submission_result(db, sub.id)
            audit.log(db, "system", "submission.evaluation_interrupted", "submission", sub.id, {})
        db.commit()
        return len(stuck)


INTERRUPTED_PROCESSING_ERROR = ("Processing was interrupted by a server restart; the previously extracted answers "
                                "were kept. Click Retry to extract the answer sheet again.")


def release_interrupted_processing(session_factory) -> int:
    """Called once at startup: a submission still PROCESSING was claimed by a request whose processing died with
    the previous process. Processing runs in one transaction, so its partial work was rolled back and the earlier
    answers are intact; mark it FAILED so faculty can retry (FAILED is re-extracted without force)."""
    with session_factory() as db:
        stuck = db.query(m.Submission).filter_by(status=PROCESSING).all()
        for sub in stuck:
            sub.status, sub.error = "FAILED", INTERRUPTED_PROCESSING_ERROR
            audit.log(db, "system", "submission.processing_interrupted", "submission", sub.id, {})
        db.commit()
        return len(stuck)
