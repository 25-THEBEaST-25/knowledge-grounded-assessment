"""Course plans (OBE), CO, PO and PSO attainment, how a class did, reports, the faculty overview and a student's own progress.

Faculty session accounts only, except /students/me/progress. A course plan is its owner's alone: everyone else, a grader or
another owner of the same assessments included, gets 404 as for a plan that does not exist. Admins have no access.
See services/course_plans.py, attainment.py, programme_attainment.py, weak_outcomes.py, trend.py, class_results.py,
report_csv.py and plan_report.py."""
from datetime import datetime, timezone
from typing import Annotated, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api import access
from backend.app.api.access import Caller
from backend.app.db.session import get_db
from backend.app.schemas.request_body import RequestBody
from backend.app.services import (
    attainment, class_results, course_plans as plans, plan_report, programme_attainment, report_csv, terms, trend, weak_outcomes,
)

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


class WeightsIn(RequestBody):
    """{assessment id: weight}; null removes one, and assessments left out are unchanged. No defaults: the weights are the
    college's policy."""
    weights: Dict[str, Optional[Annotated[float, Field(strict=True, allow_inf_nan=False)]]] = Field(max_length=500)


class TargetsIn(RequestBody):
    """Both are required; null: no target. No defaults: they are the college's policy."""
    co_target_level: Optional[float] = Field(strict=True, allow_inf_nan=False)
    po_target_level: Optional[float] = Field(strict=True, allow_inf_nan=False)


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


@router.patch("/course-plans/{plan_id}/weights")
def set_weights(plan_id: str, body: WeightsIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """How much each assessment counts in the CO levels."""
    return _change(db, plans.set_weights, plan_id, who.actor, body.weights)


@router.delete("/course-plans/{plan_id}/weights")
def clear_weights(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return _change(db, plans.clear_weights, plan_id, who.actor)


@router.patch("/course-plans/{plan_id}/targets")
def set_targets(plan_id: str, body: TargetsIn, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The level the COs, and the POs and PSOs, should reach."""
    return _change(db, plans.set_targets, plan_id, who.actor, body.model_dump())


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


@router.get("/course-plans/{plan_id}/weak-outcomes")
def get_weak_outcomes(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """What is below the target levels faculty entered, largest gap first."""
    return weak_outcomes.of_plan(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.get("/course-plans/{plan_id}/trend")
def get_trend(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The caller's own plans of the same subject, term by term."""
    return trend.of_subject(db, _wrap(plans.owned, db, plan_id, who.user.id))


@router.get("/course-plans/{plan_id}/report")
def get_report(plan_id: str, students: bool = False, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """What the printable report shows. With `students` it names them, and that it was made is recorded."""
    out = plan_report.build(db, _wrap(plans.owned, db, plan_id, who.user.id), students, who.actor, datetime.now(timezone.utc))
    db.commit()
    return out


@router.get("/course-plans/{plan_id}/distribution")
def get_plan_distribution(plan_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    return class_results.distribution(db, plans.covered(_wrap(plans.owned, db, plan_id, who.user.id)))


@router.get("/assessments/{assessment_id}/distribution")
def get_distribution(assessment_id: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """For everybody who may read the marks of the assessment, graders included."""
    a = access.assessment(db, who, assessment_id, access.VIEW)
    return {"id": str(a.id), "title": a.title, **class_results.distribution(db, [a.id])}


@router.get("/course-plans/{plan_id}/students")
def list_students(plan_id: str, sort: Literal["roll_no", "name", "percent"] = "roll_no", order: Literal["asc", "desc"] = "asc",
                  page: int = Query(1, ge=1, le=100_000), page_size: int = Query(50, ge=1, le=200),
                  db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The students with a published result in the plan, by name: its owner only."""
    of_class = class_results.students(db, _wrap(plans.owned, db, plan_id, who.user.id))
    rows = class_results.sorted_students(of_class.pop("students"), sort, order == "desc")
    return {**of_class, **class_results.page_of(rows, page, page_size)}


@router.get("/course-plans/{plan_id}/export/{report}")
def export_report(plan_id: str, report: str, db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """A CSV file. That it was made is recorded."""
    plan = _wrap(plans.owned, db, plan_id, who.user.id)
    if report not in report_csv.REPORTS:
        raise HTTPException(404, "Report not found")
    name, content = report_csv.export(db, plan, report, who.actor, datetime.now(timezone.utc))
    db.commit()
    return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": report_csv.content_disposition(name)})


@router.get("/faculty/course-comparison")
def compare_courses(academic_year: Optional[str] = Query(None, max_length=100), semester: Optional[str] = Query(None, max_length=100),
                    page: int = Query(1, ge=1, le=100_000), page_size: int = Query(10, ge=1, le=50),
                    db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """The caller's own course plans side by side."""
    return class_results.comparison(db, who.user.id, academic_year, semester, page, page_size)


@router.get("/faculty/overview")
def faculty_overview(db: Session = Depends(get_db), who: Caller = Depends(access.faculty)):
    """Over every assessment the caller is a member of, as owner or grader."""
    return attainment.overview(db, who.user.id)


@router.get("/students/me/progress")
def my_progress(db: Session = Depends(get_db), who: Caller = Depends(access.student)):
    """The student linked to this account; nothing in the request names one."""
    return attainment.progress(db, who.user)
