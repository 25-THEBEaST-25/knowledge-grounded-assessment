"""The COs, POs and PSOs of a course plan that are below the target level faculty entered, largest gap first, with what the
published results show about each. Calculated when asked for and stored nowhere.

Without a target nothing is called weak, and an outcome without a figure is listed as such and not judged. What is given beside
an outcome are figures, not causes: a hard question, a short answer sheet or a weak rubric can all lower a mean."""
from fractions import Fraction
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, class_results, content_lock, course_plans, programme_attainment
from backend.app.services.attainment import Level, exact, shown_level
from backend.app.services.programme_attainment import MAX_LEVEL, Calculated

LOWEST = 3  # questions shown for a CO


def of_plan(db: Session, plan: m.CoursePlan, co_attainment: Optional[Calculated] = None, po_attainment: Optional[Calculated] = None) -> Dict:
    of_cos, co_levels = co_attainment = co_attainment or attainment.calculate(db, plan)
    of_pos, po_values = po_attainment or programme_attainment.calculate(db, plan, co_attainment)
    cos = [{**o, "kind": "CO", "value": o["level"], "target": plan.co_target_level} for o in of_cos["outcomes"]]
    pos = [{**o, "target": plan.po_target_level} for o in of_pos["outcomes"]]
    aimed = [o for o in cos + pos if o["target"] is not None]
    weak = [o for o in aimed if o["met"] is False]
    values: Dict[str, Optional[Level]] = {**co_levels, **po_values}
    weak.sort(key=lambda o: values[o["id"]] - exact(o["target"]))  # equal gaps: COs, POs, PSOs, each by code, as they came
    means = _means_by_co(db, plan) if any(o["kind"] == "CO" for o in weak) else {}
    return {
        "co_target_level": plan.co_target_level, "po_target_level": plan.po_target_level,
        "judged": sum(o["met"] is not None for o in aimed),
        "without_figure": [{f: o[f] for f in ("kind", "code", "status")} for o in aimed if o["met"] is None],
        "weak": [{**{f: o[f] for f in ("id", "kind", "code", "description", "value", "target", "gap")},
                  **(_about_co(o, of_cos, means.get(o["id"], [])) if o["kind"] == "CO" else _about_po(o, plan.po_method))} for o in weak],
    }


def _means_by_co(db: Session, plan: m.CoursePlan) -> Dict[str, List[Dict]]:
    """The questions of each CO with a mean, lowest first."""
    of_question = {str(sq.id): str(outcome) for _, questions in course_plans.covered_questions(db, plan) for sq, outcome in questions if outcome}
    out: Dict[str, List[Dict]] = {}
    for q in class_results.question_means(db, course_plans.covered(plan)):
        if q["id"] in of_question and q["mean_percent"] is not None:
            out.setdefault(of_question[q["id"]], []).append(q)
    for questions in out.values():
        questions.sort(key=lambda q: q["mean_percent"])
    return out


def _about_co(o: Dict, of_cos: Dict, questions: List[Dict]) -> Dict:
    """Its questions with the lowest means, and its level in each assessment, lowest first."""
    alone = [{"id": a["id"], "title": a["title"], **{f: x[f] for f in ("level", "reached", "students", "share_percent")}}
             for a in of_cos["assessments"] for x in a["outcomes"] if x["id"] == o["id"] and x["level"] is not None]
    return {"questions": [{f: q[f] for f in ("id", "assessment", "question", "text", "mean_percent", "answers")} for q in questions[:LOWEST]],
            "assessments": sorted(alone, key=lambda a: a["level"]), "cos": [], "highest_possible": None}


def _about_po(o: Dict, method: Optional[str]) -> Dict:
    """The COs in its figure, lowest level first. Under scaled strength, weak mappings alone can keep it below a target:
    `highest_possible` is the figure if all those COs were at level 3."""
    used = [c for c in o["contributions"] if c["level"] is not None]
    highest = Fraction(MAX_LEVEL * sum(c["strength"] for c in used), o["divisor"]) if method == "scaled_strength" else None
    return {"questions": [], "assessments": [], "highest_possible": shown_level(highest),
            "cos": sorted(({f: c[f] for f in ("id", "code", "level", "strength")} for c in used),
                          key=lambda c: (c["level"], content_lock.natural(c["code"])))}
