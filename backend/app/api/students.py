"""The student's own view of assigned assessments, and uploading its own answer sheet. See services/student_portal.py.

Every route needs a student session; writes also its CSRF token and an allowed Origin (checked before the body is read,
in http_limits.AuthBeforeBodyMiddleware). The student is the one linked to the account at registration; nothing in the
request names a student."""
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.app.api import access
from backend.app.api.access import Caller
from backend.app.api.assessments import _bg_process_and_evaluate, _upload_lock, _wrap
from backend.app.db.session import get_db
from backend.app.services import student_notices as notices
from backend.app.services import student_portal as portal
from backend.app.services import submission_service as subs

router = APIRouter(prefix="/students/me", tags=["Student"])
NOT_FOUND = "Assessment not found"


def _assigned(db: Session, who: Caller, assessment_id: str):
    try:
        return portal.assigned_assessment(db, who.user, uuid.UUID(str(assessment_id)))
    except (ValueError, LookupError):
        raise HTTPException(404, NOT_FOUND)


@router.get("/assessments")
def my_assessments(db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    return portal.my_assessments(db, who.user)


@router.get("/notices")
def my_notices(db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    """What faculty changed in this student's assessments, newest first. Kept after a removal from the roster."""
    return notices.mine(db, who.user)


@router.get("/assessments/{assessment_id}")
def my_assessment(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    a, student = _assigned(db, who, assessment_id)
    return portal.assessment_view(db, a, student, who.user, detail=True)


@router.post("/assessments/{assessment_id}/submissions", status_code=201)
def upload_my_sheet(assessment_id: str, bg: BackgroundTasks, file: UploadFile = File(...),
                    questions_version: str = Form("", max_length=64),
                    instructions_version: str = Form("", max_length=64), db: Session = Depends(get_db),
                    who: Caller = Depends(access.student)):
    """Once per assessment, while uploads are open. OCR then runs in the background; faculty confirm it, evaluate and
    review as for any sheet. Marks reach the student only when faculty publish them.
    `questions_version`, `instructions_version`: those the assignment named when the student read it; 409 if the
    questions or the instructions have changed since."""
    a, student = _assigned(db, who, assessment_id)
    content = file.file.read()
    with _upload_lock("sheet", a.id):
        try:
            out = _wrap(portal.student_upload, db, a, student, who.user, filename=file.filename or "upload",
                        content=content, questions_version=questions_version, instructions_version=instructions_version)
        except portal.StudentPortalError as exc:
            raise HTTPException(422, str(exc))
        except (portal.AlreadySubmitted, portal.StaleQuestions) as exc:
            raise HTTPException(409, str(exc))
        except LookupError:  # removed from the roster since the request began
            raise HTTPException(404, NOT_FOUND)
        db.commit()  # the student's sheet is safe before anything else can be refused
        try:
            claimed = subs.claim_processing(db, uuid.UUID(out["submission_id"]))
            db.commit()
        except subs.SubmissionBusyError:  # e.g. a question was edited just now: faculty process the sheet later
            db.rollback()
            claimed = False
    if claimed:
        bg.add_task(_bg_process_and_evaluate, uuid.UUID(out["submission_id"]), who.actor, False)
    return {"submission_id": out["submission_id"], "status": "Received"}
