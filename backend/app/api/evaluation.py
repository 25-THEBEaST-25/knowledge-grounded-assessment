import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.api import access
from backend.app.api.access import GRADE, VIEW, Caller
from backend.app.db.session import get_db
from backend.app.schemas.evaluation import (
    EvaluationRequest,
    EvaluationResponse,
)
from backend.app.services import orchestrator_service
from backend.app.services.visible_text import empty_model_answers
from backend.app.services.orchestrator_service import NO_OWNER, evaluate_with_orchestrator, get_trace
from backend.app.services.evaluation_service import (
    GeminiUnavailableError,
    evaluate_answer,  # noqa: F401  called by name from outside (backend/tests/test_handwritten_api.py)
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/evaluation",
    tags=["Evaluation"],
)


def owner_of(who: Caller) -> str:
    return orchestrator_service.user_owner(who.user.id)


@router.post("/evaluate", response_model=EvaluationResponse)
def evaluate(request: EvaluationRequest, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Evaluate an answer through the assessment orchestrator. An account must name an assessment it may grade: the
    retrieval uses that assessment's approved material."""
    assessment_id = access.named_assessment(db, who, request.assessment_id, GRADE)
    if problem := empty_model_answers([(request.question_id, request.model_answer)]):
        raise HTTPException(status_code=422, detail=problem)
    try:
        result = evaluate_with_orchestrator(
            assessment_id=assessment_id,
            question_id=request.question_id,
            question=request.question,
            student_answer=request.student_answer,
            model_answer=request.model_answer,
            rubric=request.rubric,
            trace_owner=owner_of(who),
        )
        return result

    except GeminiUnavailableError as exc:
        logger.warning("Evaluation unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    except Exception:
        logger.exception("Orchestrated evaluation failed")
        raise HTTPException(
            status_code=500,
            detail="Evaluation failed. Please try again later.",
        ) from None


@router.get("/trace/{trace_id}")
def get_evaluation_trace(trace_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """A trace, only to whoever may see it: the account that created it, or a member of the assessment it was created
    for. A trace with no owner (NO_OWNER) is visible to nobody."""
    trace = get_trace(trace_id)
    owner, assessment_id = orchestrator_service.trace_owner(trace_id)
    if trace is None or not _may_see(db, who, owner, assessment_id):
        raise HTTPException(status_code=404, detail="Trace not found.")
    return trace


def _may_see(db: Session, who: Caller, owner: str, assessment_id) -> bool:
    if owner == owner_of(who):
        return True
    if owner == NO_OWNER or not assessment_id:
        return False
    try:
        access.assessment(db, who, assessment_id, VIEW)  # an account's trace always names a real assessment
    except HTTPException:
        return False
    return True
