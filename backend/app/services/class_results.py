"""How a class did, for faculty: the distribution of published results, courses side by side, and the students of one course
plan. Calculated when asked for, from published results of current answer sheets only, as services/attainment.py does.

A result's percentage is its final total over its maximum, both as published. One without a total or a maximum has none: it
is counted as such and never read as 0. A distribution holds no names. Of a small class it can still point to a person, but
who may read it may read the marks themselves."""
from math import fsum
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, content_lock, course_plans, review_service, terms
from backend.app.services.attainment import SAME, percent, percent_of_answers, shown
from backend.app.services.review_service import PublishedResult

BANDS = 10


def _percent(r: PublishedResult) -> Optional[float]:
    return None if r.final_total is None else percent(r.final_total, r.max_total)


def _mean(values: List[float]) -> Optional[float]:
    return fsum(values) / len(values) if values else None


def _bands(percentages: List[float]) -> List[Dict]:
    """0 to under 10, 10 to under 20, ... and 90 to 100, which includes 100."""
    counts = [0] * BANDS
    for p in percentages:
        counts[max(0, min(BANDS - 1, int((p + SAME) // (100 / BANDS))))] += 1
    return [{"from": 10 * i, "to": 10 * (i + 1), "count": n} for i, n in enumerate(counts)]


def unpublished_sheets(db: Session, assessments) -> int:
    """Current sheets whose result students cannot see, whatever the reason. `assessments`: ids, or a query for them."""
    return db.scalar(select(func.count()).select_from(m.Submission)
                     .outerjoin(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id)
                     .where(m.Submission.assessment_id.in_(assessments), review_service.is_current(),
                            func.coalesce(m.AssessmentResult.published, False).is_(False)))


def without_sheet(db: Session, assessments) -> int:
    """Students on the roster of one of these assessments who have no answer sheet in it. Once for each assessment."""
    sheet = select(m.Submission.id).where(m.Submission.assessment_id == m.AssessmentStudent.assessment_id,
                                          m.Submission.student_id == m.AssessmentStudent.student_id).exists()
    return db.scalar(select(func.count()).select_from(m.AssessmentStudent).where(m.AssessmentStudent.assessment_id.in_(assessments), ~sheet))


def distribution(db: Session, assessments) -> Dict:
    """Each published result counts once: for a plan, a student with two assessments is in it twice."""
    results = review_service.published_results(db, m.Submission.assessment_id.in_(assessments))
    percentages = [p for p in map(_percent, results) if p is not None]
    return {
        "results": len(results), "without_percent": len(results) - len(percentages), "unpublished": unpublished_sheets(db, assessments),
        "without_sheet": without_sheet(db, assessments),
        "mean": shown(_mean(percentages)), "median": shown(median(percentages)) if percentages else None,
        "min": shown(min(percentages, default=None)), "max": shown(max(percentages, default=None)),
        "bands": _bands(percentages), "questions": _by_question(db, results),
    }


def question_means(db: Session, assessments) -> List[Dict]:
    return _by_question(db, review_service.published_results(db, m.Submission.assessment_id.in_(assessments)))


def _by_question(db: Session, results: List[PublishedResult]) -> List[Dict]:
    """The mean percentage of the answers to each question, by assessment and in paper order. `without_percent`: nobody decided
    the marks, or the question had no maximum."""
    titles = {a.id: a for a in db.scalars(select(m.Assessment).where(m.Assessment.id.in_({r.submission.assessment_id for r in results})))}
    asked: Dict = {}
    for r in results:
        for a in r.answers:
            asked.setdefault((r.submission.assessment_id, a.question.id), (a.question, []))[1].append(a)
    rows = []
    for (assessment_id, question_id), (question, answers) in asked.items():
        percentages = [p for p in (percent_of_answers([a]) for a in answers if a.final_marks is not None) if p is not None]
        rows.append((titles[assessment_id].created_at, str(assessment_id), content_lock.natural(question.full_id), {
            "id": str(question_id), "assessment": titles[assessment_id].title, "question": question.full_id, "text": question.text,
            "answers": len(percentages), "without_percent": len(answers) - len(percentages), "mean_percent": shown(_mean(percentages))}))
    return [row for *_, row in sorted(rows, key=lambda x: x[:3])]


# ---------- the students of one plan ----------
SORTS = ("roll_no", "name", "percent")


def students(db: Session, plan: m.CoursePlan) -> Dict:
    """Everybody with a published result in the plan, by roll number: percentage over all their results, and each CO."""
    results = review_service.published_results(db, m.Submission.assessment_id.in_(course_plans.covered(plan)))
    outcomes, rule = course_plans.outcomes_of(db, plan), course_plans.rule_of(plan)
    of_outcome: Dict = {o.id: set() for o in outcomes}
    for question_id, outcome_id in db.execute(select(m.QuestionOutcome.subquestion_id, m.QuestionOutcome.course_outcome_id)
                                              .where(m.QuestionOutcome.plan_id == plan.id)):
        of_outcome.get(outcome_id, set()).add(question_id)
    of_student: Dict = {}
    for r in results:
        of_student.setdefault(r.submission.student_id, []).append(r)
    people = {s.id: s for s in db.scalars(select(m.Student).join(m.Submission, m.Submission.student_id == m.Student.id)
                                          .where(m.Submission.assessment_id.in_(course_plans.covered(plan))).distinct())}
    rows = [_student(people[sid], of, outcomes, of_outcome, rule) for sid, of in of_student.items() if sid in people]
    rows.sort(key=lambda row: content_lock.natural(m.roll_key(row["roll_no"])))
    return {"rule_set": rule is not None, "weighted": bool(course_plans.weights_of(db, plan)), "target_percent": rule and rule["target_percent"], "outcomes": [{"id": str(o.id), "code": o.code} for o in outcomes],
            "unpublished": unpublished_sheets(db, course_plans.covered(plan)), "students": rows}


def _student(who: m.Student, results: List[PublishedResult], outcomes, of_outcome: Dict, rule: Optional[Dict]) -> Dict:
    counted = [r for r in results if _percent(r) is not None]
    marks, maximum = (shown(fsum(getattr(r, f) for r in counted)) if counted else None for f in ("final_total", "max_total"))
    return {
        "roll_no": who.roll_no, "name": who.name, "results": len(results), "marks": marks, "max_marks": maximum,
        "percent": shown(percent(marks, maximum)) if counted else None,
        "outcomes": [_reached([a for r in results for a in r.answers if a.question.id in of_outcome[o.id]], o, rule) for o in outcomes],
    }


def _reached(answers: list, outcome: m.CourseOutcome, rule: Optional[Dict]) -> Dict:
    """`reached` is None when it cannot be said: no rule, no such answer, or an answer whose marks nobody decided."""
    undecided = any(a.final_marks is None for a in answers)
    p = None if undecided or not answers else percent_of_answers(answers)
    return {"id": str(outcome.id), "code": outcome.code, "percent": shown(p), "undecided": undecided,
            "reached": None if p is None or rule is None else attainment.reaches(p, rule)}


def sorted_students(rows: List[Dict], by: str, descending: bool) -> List[Dict]:
    """`rows` come by roll number, which also decides between equals. Without a percentage: last, either way."""
    if by == "percent":
        known = sorted((r for r in rows if r["percent"] is not None), key=lambda r: r["percent"], reverse=descending)
        return known + [r for r in rows if r["percent"] is None]
    if by == "name":
        return sorted(rows, key=lambda r: m.roll_key(r["name"] or ""), reverse=descending)
    return rows[::-1] if descending else rows


def page_of(rows: list, page: int, size: int) -> Dict:
    return {"total": len(rows), "page": page, "page_size": size, "rows": rows[(page - 1) * size: page * size]}


# ---------- courses side by side ----------
def comparison(db: Session, user_id, academic_year: Optional[str], semester: Optional[str], page: int, size: int) -> Dict:
    """The caller's own plans. Only those of the page are calculated."""
    plans = db.execute(select(m.CoursePlan, m.Subject, m.Programme).join(m.Subject, m.Subject.id == m.CoursePlan.subject_id)
                       .outerjoin(m.Programme, m.Programme.id == m.CoursePlan.programme_id)
                       .where(m.CoursePlan.owner_user_id == user_id).order_by(m.Subject.code, m.CoursePlan.term_key, m.CoursePlan.id)).all()
    chosen = page_of([row for row in plans if terms.matches(row[0], academic_year, semester)], page, size)
    chosen["rows"] = [_course(db, *row) for row in chosen["rows"]]
    return {"terms": terms.distinct(plan for plan, *_ in plans), **chosen}


def _course(db: Session, plan: m.CoursePlan, subject: m.Subject, programme: Optional[m.Programme]) -> Dict:
    figures = attainment.of_plan(db, plan)
    totals = db.execute(select(m.AssessmentResult.final_total, m.AssessmentResult.max_total)
                        .join(m.Submission, m.Submission.id == m.AssessmentResult.submission_id)
                        .where(m.Submission.assessment_id.in_(course_plans.covered(plan)), review_service.is_current(),
                               m.AssessmentResult.published.is_(True)))
    percentages = [p for p in (percent(total, maximum) for total, maximum in totals if total is not None) if p is not None]
    return {"plan_id": str(plan.id), "subject": {"id": str(subject.id), "code": subject.code, "name": subject.name}, **terms.of(plan),
            "programme": programme and programme.name, "rule_set": figures["rule"] is not None, "assessments": len(figures["assessments"]),
            "results": figures["results"], "mean_percent": shown(_mean(percentages)),
            "outcomes": [{f: o[f] for f in ("id", "code", "status", "level", "share_percent", "students", "reached")} for o in figures["outcomes"]]}
