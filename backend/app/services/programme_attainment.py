"""PO and PSO attainment, calculated from CO levels when somebody asks and stored nowhere.

For one PO or PSO of a course plan, over the COs mapped to it that have a level (0 to 3, services/attainment.py):

    weighted_mean    sum(level x strength) / sum(strength)
    scaled_strength  sum(level x strength) / (3 x number of those COs)

These are two common formulas and they give different figures. Which one applies is the college's policy: faculty choose one
in the plan, there is no default, and without a choice nothing is calculated. Only direct attainment, from assessments, is
covered: no surveys.

A mapped CO without a level is left out of both sums and named beside the figure, never counted as 0. For a programme, the
figure of an outcome is the mean over the owner's courses (plans) that have one. Figures by different methods are not on the
same scale, so then there is no mean. docs/obe-attainment.md has a worked example."""
import re
from collections import Counter
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, content_lock, course_plans, programmes, terms

MAX_LEVEL = 3


def _shown(value: Optional[Fraction]) -> Optional[float]:
    """Exact until it is shown."""
    return None if value is None else round(float(value), 4)


def _divisor(method: str, strengths: List[int]) -> int:
    return sum(strengths) if method == "weighted_mean" else MAX_LEVEL * len(strengths)


def _of_outcome(method: Optional[str], rule: Optional[Dict], mapped: List[Tuple[Dict, int]]) -> Tuple[Dict, Optional[Fraction]]:
    """`mapped`: the figures of each CO mapped to it, with the strength."""
    used = [(co, strength) for co, strength in mapped if co["level"] is not None]
    products = {co["id"]: co["level"] * strength for co, strength in used} if method else {}
    status = ("method_not_chosen" if method is None else "rule_not_set" if rule is None else "not_mapped" if not mapped
              else "no_data" if not used else "calculated")
    total = divisor = value = None
    if status == "calculated":
        total, divisor = sum(products.values()), _divisor(method, [strength for _, strength in used])
        value = Fraction(total, divisor)
    return {
        "status": status, "value": _shown(value), "total": total, "divisor": divisor, "used": len(products),
        "left_out": [co["code"] for co, _ in mapped if co["level"] is None],
        "contributions": [{"id": co["id"], "code": co["code"], "status": co["status"], "level": co["level"], "strength": strength,
                           "contribution": products.get(co["id"])} for co, strength in mapped],
    }, value


def _course(db: Session, plan: m.CoursePlan, co_attainment: Optional[Dict] = None) -> Tuple[Dict, Dict]:
    """The figures of every PO and PSO of the plan, and their exact values by id."""
    of_cos = co_attainment or attainment.of_plan(db, plan)
    cos = {o["id"]: o for o in of_cos["outcomes"]}
    strengths = {(str(x.course_outcome_id), str(x.programme_outcome_id)): x.strength for x in course_plans.mappings_of(db, plan)}
    rows, exact = [], {}
    for po in course_plans.programme_outcomes_of(db, plan):
        mapped = [(co, strengths[co_id, str(po.id)]) for co_id, co in cos.items() if (co_id, str(po.id)) in strengths]
        figures, exact[str(po.id)] = _of_outcome(plan.po_method, of_cos["rule"], mapped)
        rows.append({"id": str(po.id), "kind": po.kind, "code": po.code, "description": po.description, **figures})
    return {"method": plan.po_method, "rule_set": of_cos["rule"] is not None, "results": of_cos["results"], "outcomes": rows}, exact


def of_plan(db: Session, plan: m.CoursePlan, co_attainment: Optional[Dict] = None) -> Dict:
    return _course(db, plan, co_attainment)[0]


def _match(outcome) -> Tuple[str, str]:
    """"PO1", "PO 1" and "po-1" of different plans are one outcome. Only what separates the letters from the number is left
    out: PO1.1 is not PO11."""
    kind, code = (outcome["kind"], outcome["code"]) if isinstance(outcome, dict) else (outcome.kind, outcome.code)
    return kind, re.sub(r"(?<=[^\W\d_])[\s\-_.]+(?=\d)", "", m.roll_key(code))


def of_programme(db: Session, programme: m.Programme, academic_year: Optional[str] = None, semester: Optional[str] = None) -> Dict:
    """Over the owner's own plans of the programme, one for each course and term."""
    everything = db.execute(
        select(m.CoursePlan, m.Subject).join(m.Subject, m.Subject.id == m.CoursePlan.subject_id)
        .where(m.CoursePlan.programme_id == programme.id, m.CoursePlan.owner_user_id == programme.owner_user_id)
        .order_by(m.Subject.code, m.CoursePlan.term_key)).all()
    courses, outcomes, methods = [], {}, set()
    twice = {key for plan, _ in everything for key, n in Counter(
        _match(po) for po in course_plans.programme_outcomes_of(db, plan)).items() if n > 1}  # one plan has both spellings
    for plan, subject in everything:
        if not terms.matches(plan, academic_year, semester):
            continue
        figures, exact = _course(db, plan)
        course = {"plan_id": str(plan.id), "subject": {"id": str(subject.id), "code": subject.code, "name": subject.name}, **terms.of(plan)}
        courses.append({**course, "method": plan.po_method, "rule_set": figures["rule_set"], "results": figures["results"]})
        for row in figures["outcomes"]:
            value = exact[row["id"]]
            if value is not None:
                methods.add(plan.po_method)
            loose = _match(row)
            key = (row["kind"], m.roll_key(row["code"])) if loose in twice else loose
            outcomes.setdefault(key, []).append((row, course, value))
    ordered = sorted(outcomes.items(), key=lambda x: (x[0][0], content_lock.natural(x[0][1])))
    return {
        "programme": programmes.view(programme, len(everything)), "methods": sorted(methods), "mixed_methods": len(methods) > 1,
        "terms": terms.distinct(plan for plan, _ in everything), "courses": courses,
        "outcomes": [_over_courses(kind, rows, mixed=len(methods) > 1) for (kind, _), rows in ordered],
    }


def _over_courses(kind: str, rows: List[Tuple[Dict, Dict, Optional[Fraction]]], mixed: bool) -> Dict:
    values = [value for _, _, value in rows if value is not None]
    status = "no_data" if not values else "mixed_methods" if mixed else "calculated"
    mean = sum(values, Fraction(0)) / len(values) if status == "calculated" else None
    return {
        "kind": kind, "code": rows[0][0]["code"], "status": status, "mean": _shown(mean), "used": len(values), "left_out": len(rows) - len(values),
        # Each plan has its own text for a code: a mean over two different outcomes would mean nothing, so the page says it.
        "descriptions_differ": len({" ".join(m.roll_key(row["description"]).split()) for row, _, _ in rows}) > 1,
        "courses": [{**course, "description": row["description"], "status": row["status"], "value": row["value"], "left_out": row["left_out"]}
                    for row, course, _ in rows],
    }
