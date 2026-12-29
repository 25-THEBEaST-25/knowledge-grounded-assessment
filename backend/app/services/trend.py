"""One subject over the terms its faculty member taught it: the level of each CO and the figure of each PO and PSO in each of
their own course plans. Calculated when asked for and stored nowhere.

Terms are free text and SNAPTIX has no calendar, so their order is the best that can honestly be said: by academic year as
text, numbers by value ("2025-26" before "2026-27"); within a year by the date of the first answer sheet, since "Even" may
come after "Odd"; then by semester as text. Plans without a year come last: nothing says where they belong.

Outcomes are matched by code. Figures made under another rule, other weights, another method or another matrix are not on one
scale: `differs` says so, and no change between terms is calculated."""
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, content_lock, course_plans, programme_attainment, terms, upload_pause
from backend.app.services.attainment import exact

_NOT_THERE = {"status": "not_in_plan", "value": None, "description": None}
_NO_DATE = datetime.max.replace(tzinfo=timezone.utc)


def _place(plan: m.CoursePlan, first_sheet: Optional[datetime]) -> tuple:
    year, _, semester = plan.term_key.partition("\n")
    return not year, content_lock.natural(year), first_sheet or _NO_DATE, content_lock.natural(semester), str(plan.id)


def _first_sheet(db: Session, plan: m.CoursePlan) -> Optional[datetime]:
    found = db.scalar(select(func.min(m.Submission.created_at)).where(m.Submission.assessment_id.in_(course_plans.covered(plan))))
    return found and upload_pause.aware(found)


def of_subject(db: Session, plan: m.CoursePlan) -> Dict:
    """Over the plans of the same subject and owner as `plan`."""
    plans = [(p, _first_sheet(db, p)) for p in db.scalars(select(m.CoursePlan).where(
        m.CoursePlan.subject_id == plan.subject_id, m.CoursePlan.owner_user_id == plan.owner_user_id))]
    plans.sort(key=lambda x: _place(*x))
    columns, outcomes = [], []  # one entry for each plan
    for p, first in plans:
        calculated = attainment.calculate(db, p)
        of_cos, of_pos = calculated[0], programme_attainment.of_plan(db, p, calculated)
        columns.append({
            "plan_id": str(p.id), **terms.of(p), "current": p.id == plan.id, "first_sheet_at": first and first.isoformat(),
            "results": of_cos["results"], "rule": of_cos["rule"], "method": p.po_method, "weighting": of_cos["weighting"]["status"],
            "weights": [{"assessment": a["title"], "weight": a["weight"]} for a in of_cos["assessments"] if a["weight"] is not None]})
        outcomes.append([{**o, "kind": "CO", "value": o["level"]} for o in of_cos["outcomes"]] + of_pos["outcomes"])
    return {"terms": columns, "differs": _differs(columns, outcomes), "outcomes": _by_code(outcomes)}


def _by_code(plans: List[List[Dict]]) -> List[Dict]:
    key = programme_attainment.matching(plans)
    found: Dict[Tuple[str, str], Dict[int, Dict]] = {}
    for i, outcomes in enumerate(plans):
        for o in outcomes:
            found.setdefault(key(o), {})[i] = o
    rows = []
    for (kind, _), of in sorted(found.items(), key=lambda x: (x[0][0], content_lock.natural(x[0][1]))):  # CO, PO, PSO
        calculated = [o for o in of.values() if o["value"] is not None]
        rows.append({
            "kind": kind, "code": of[max(of)]["code"], "descriptions_differ": programme_attainment.differ(o["description"] for o in of.values()),
            "mapping_differs": kind != "CO" and len({_mapping(o) for o in calculated}) > 1,
            "values": [{f: of[i][f] for f in _NOT_THERE} if i in of else _NOT_THERE for i in range(len(plans))]})
    return rows


def _mapping(po: Dict) -> frozenset:
    return frozenset((programme_attainment.code_key("CO", c["code"]), c["strength"]) for c in po["contributions"])


def _differs(columns: List[Dict], outcomes: List[List[Dict]]) -> Dict:
    """Among the terms that have a figure it matters for. Weights are compared by the titles of the assessments and in
    proportion, 20 and 30 being 40 and 60. Other titles count as other weights: SNAPTIX cannot tell which exams correspond."""
    with_co, with_po = ([c for c, of in zip(columns, outcomes) if any(o["value"] is not None and (o["kind"] == "CO") is co for o in of)]
                        for co in (True, False))
    return {"rule": len({tuple(sorted(c["rule"].items())) for c in with_co}) > 1, "weights": len({_proportions(c["weights"]) for c in with_co}) > 1,
            "method": len({c["method"] for c in with_po}) > 1}


def _proportions(weights: List[Dict]) -> tuple:
    total = sum(exact(w["weight"]) for w in weights)
    return tuple(sorted((m.roll_key(w["assessment"]), exact(w["weight"]) / total) for w in weights))
