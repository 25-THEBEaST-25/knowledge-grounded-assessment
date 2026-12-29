"""Everything the printable report of a course plan shows, read at one moment, so that its tables agree with each other.

With the students it holds names and marks, like the CSV report of the same figures: that it was made is then recorded, and how
many students are in it, not who."""
from datetime import datetime
from typing import Dict

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, audit, class_results, course_plans, programme_attainment, report_csv, terms, weak_outcomes


def build(db: Session, plan: m.CoursePlan, with_students: bool, actor: audit.Actor, now: datetime) -> Dict:
    """The caller commits."""
    subject, programme = db.get(m.Subject, plan.subject_id), plan.programme_id and db.get(m.Programme, plan.programme_id)
    cos = attainment.calculate(db, plan)
    pos = programme_attainment.calculate(db, plan, cos)
    students = class_results.students(db, plan) if with_students else None
    if students:
        audit.log(db, actor, "course_plan.exported", "course_plan", plan.id,
                  {"report": "printable", "results": cos[0]["results"], "students": len(students["students"])})
    return {
        "made_at": now.isoformat(), "subject": {"id": str(subject.id), "code": subject.code, "name": subject.name}, **terms.of(plan),
        "programme": programme and {"name": programme.name, "department": programme.department, "institution": programme.institution},
        "attainment": cos[0], "programme_attainment": pos[0], "weak_outcomes": weak_outcomes.of_plan(db, plan, cos, pos),
        "distribution": class_results.distribution(db, course_plans.covered(plan)), "missing": report_csv.missing(db, plan, cos[0]),
        "students": students,
    }
