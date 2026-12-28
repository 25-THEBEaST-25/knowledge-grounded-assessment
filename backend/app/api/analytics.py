"""Course plans (OBE), CO attainment, the faculty overview and a student's own progress.

Faculty session accounts only, except /students/me/progress. A course plan is its owner's alone: everyone else, a grader or
another owner of the same assessments included, gets 404 as for a plan that does not exist. Admins have no access.
See services/course_plans.py and services/attainment.py."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api import access
from backend.app.api.access import Caller
from backend.app.db.session import get_db
from backend.app.schemas.request_body import RequestBody
from backend.app.services import attainment, course_plans as plans, programme_attainment, terms

router = APIRouter(tags=["Analytics"])


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except plans.NotFound as exc:
        raise HTTPException(404, str(exc))
    except plans.PlanConflict as exc:
        raise HTTPException(409, str(exc))
    except (plans.PlanError, terms.TermError) as exc:
        raise HTTPException(422, str(exc))


def _change(db: Session, fn, *a, view=plans.view):
    """Make one change, commit, and answer with the plan as it is then."""
    try:
        plan = _wrap(fn, db, *a)
        db.commit()
    except IntegrityError:  # e.g. the same plan made twice, or a question removed, at the same moment
        db.rollback()
        raise HTTPException(409, "This was changed at the same moment. Nothing was saved; reload and try again.")
    return view(db, plan)


class PlanIn(RequestBody):
    subject_id: str
    academic_year: Optional[str] = None
    semester: Optional[str] = None


class TermIn(RequestBody):
    """Both are required; null: none."""
    academic_year: Optional[str]
    semester: Optional[str]


class PlanProgrammeIn(RequestBody):
    programme_id: Optional[str]  # required; null takes the plan out of its programme


class MethodIn(RequestBody):
    """No default: which formula applies is the college's decision."""
    method: Optional[Literal["weighted_mean", "scaled_strength"]]  # required; null clears it


class RuleIn(RequestBody):
    """All four or nothing. No defaults: the values are the college's policy."""
    target_percent: float = Field(strict=True, allow_inf_nan=False)
    level1_percent: float = Field(strict=True, allow_inf_nan=False)
    level2_percent: float = Field(strict=True, allow_inf_nan=False)
    level3_percent: float = Field(strict=True, allow_inf_nan=False)


class OutcomeIn(RequestBody):
    code: str
    description: str


class ProgrammeOutcomeIn(OutcomeIn):
    kind: Literal["PO", "PSO"]


class OutcomePatch(RequestBody):
    """Fields left out are unchanged; the defaults are never used (exclude_unset)."""
    code: str = ""
    description: str = ""


class ProgrammeOutcomePatch(OutcomePatch):
    kind: Literal["PO", "PSO"] = "PO"


class MappingIn(RequestBody):
    course_outcome_id: str
    programme_outcome_id: str
    strength: Optional[int] = Field(strict=True, ge=1, le=3)  # required; null removes the mapping


class QuestionIn(RequestBody):
    course_outcome_id: Optional[str]  # required; null unmaps the question


# ---------- plans ----------
@router.get("/course-plans")
def list_plans(db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return plans.mine(db, who.user.id)


@router.post("/course-plans", status_code=201)
def create_plan(body: PlanIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.create, who.actor, body.subject_id, body.academic_year, body.semester)


@router.get("/course-plans/{plan_id}")
def get_plan(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return plans.view(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.delete("/course-plans/{plan_id}")
def delete_plan(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.delete, plan_id, who.actor, view=lambda _db, _plan: {"deleted": True})


@router.patch("/course-plans/{plan_id}/term")
def set_term(plan_id: str, body: TermIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.set_term, plan_id, who.actor, body.academic_year, body.semester)


@router.patch("/course-plans/{plan_id}/programme")
def set_programme(plan_id: str, body: PlanProgrammeIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.set_programme, plan_id, who.actor, body.programme_id)


@router.patch("/course-plans/{plan_id}/method")
def set_method(plan_id: str, body: MethodIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """How PO and PSO attainment is calculated from the CO levels."""
    return _change(db, plans.set_method, plan_id, who.actor, body.method)


@router.patch("/course-plans/{plan_id}/rule")
def set_rule(plan_id: str, body: RuleIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.set_rule, plan_id, who.actor, body.model_dump())


@router.delete("/course-plans/{plan_id}/rule")
def clear_rule(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.set_rule, plan_id, who.actor, None)


@router.post("/course-plans/{plan_id}/outcomes", status_code=201)
def add_outcome(plan_id: str, body: OutcomeIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.add_outcome, plan_id, who.actor, body.code, body.description)


@router.patch("/course-plans/{plan_id}/outcomes/{outcome_id}")
def change_outcome(plan_id: str, outcome_id: str, body: OutcomePatch, db: Session = Depends(get_db),
                   who: Caller = Depends(access.faculty)):
    return _change(db, plans.change_outcome, plan_id, who.actor, outcome_id, body.model_dump(exclude_unset=True))


@router.delete("/course-plans/{plan_id}/outcomes/{outcome_id}")
def remove_outcome(plan_id: str, outcome_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.remove_outcome, plan_id, who.actor, outcome_id)


@router.post("/course-plans/{plan_id}/programme-outcomes", status_code=201)
def add_programme_outcome(plan_id: str, body: ProgrammeOutcomeIn, db: Session = Depends(get_db),
                          who: Caller = Depends(access.faculty)):
    return _change(db, plans.add_programme_outcome, plan_id, who.actor, body.kind, body.code, body.description)


@router.patch("/course-plans/{plan_id}/programme-outcomes/{outcome_id}")
def change_programme_outcome(plan_id: str, outcome_id: str, body: ProgrammeOutcomePatch, db: Session = Depends(get_db),
                             who: Caller = Depends(access.faculty)):
    return _change(db, plans.change_programme_outcome, plan_id, who.actor, outcome_id, body.model_dump(exclude_unset=True))


@router.delete("/course-plans/{plan_id}/programme-outcomes/{outcome_id}")
def remove_programme_outcome(plan_id: str, outcome_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.remove_programme_outcome, plan_id, who.actor, outcome_id)


@router.patch("/course-plans/{plan_id}/mappings")
def set_mapping(plan_id: str, body: MappingIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """One cell of the CO-PO/PSO matrix."""
    return _change(db, plans.set_mapping, plan_id, who.actor, body.course_outcome_id, body.programme_outcome_id, body.strength)


@router.get("/course-plans/{plan_id}/questions")
def list_questions(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return plans.questions_view(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.patch("/course-plans/{plan_id}/questions/{question_id}")
def map_question(plan_id: str, question_id: str, body: QuestionIn, db: Session = Depends(get_db),
                 who: Caller = Depends(access.faculty)):
    return _change(db, plans.map_question, plan_id, who.actor, question_id, body.course_outcome_id, view=plans.questions_view)


# ---------- calculated when asked for ----------
@router.get("/course-plans/{plan_id}/attainment")
def get_attainment(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return attainment.of_plan(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.get("/course-plans/{plan_id}/programme-attainment")
def get_programme_attainment(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The plan's POs and PSOs, with every CO that went into them."""
    return programme_attainment.of_plan(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.get("/faculty/overview")
def faculty_overview(db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Over every assessment the caller is a member of, as owner or grader."""
    return attainment.overview(db, who.user.id)


@router.get("/students/me/progress")
def my_progress(db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    """The student linked to this account; nothing in the request names one."""
    return attainment.progress(db, who.user)
