
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field

from backend.app.schemas.evaluator_contracts import CriterionScoreResult, EvaluationTrace
from backend.app.schemas.request_body import RequestBody


class EvaluationRequest(RequestBody):
    question: str
    student_answer: str
    model_answer: str
    rubric: dict
    assessment_id: str = "demo-assessment"
    question_id: str = "demo-question"


class EvaluationResponse(BaseModel):
    score: float = Field(default=0)
    max_score: float = Field(default=0)

    concept_score: float = Field(default=0)
    accuracy_score: float = Field(default=0)
    precision_score: float = Field(default=0)
    technical_terminology_score: float = Field(default=0)

    strengths: List[str] = Field(default_factory=list)
    missing_concepts: List[str] = Field(default_factory=list)
    feedback: str = ""

    confidence: float = Field(default=0, ge=0, le=1)
    combined_confidence: Optional[float] = None
    ocr_confidence: Optional[float] = None
    mapping_confidence: Optional[float] = None
    needs_review: bool = False
    ocr_uncertain: Optional[bool] = False
    visual_fallback_used: Optional[bool] = False

    criteria_breakdown: Optional[Union[List[CriterionScoreResult], List[Dict[str, Any]], Dict[str, Any]]] = None
    evaluation_trace: Optional[Union[Dict[str, Any], EvaluationTrace]] = None


