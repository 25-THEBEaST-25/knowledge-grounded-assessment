"""CO attainment, the faculty overview and a student's progress: calculated from published results when somebody asks, and
stored nowhere, so nothing can be out of date.

Only published results of a student's current sheet count (review_service.published_results). For one CO:

    student's percentage = final marks / maximum, summed over the questions mapped to the CO, as published
    share                = students at or above the target / students with at least one such question
    level                = the highest cut-off the share reaches, else 0

A very old result can hold an answer whose marks nobody decided. That student is left out of the CO and counted as `undecided`:
without the question the percentage would flatter them, and 0 for it would be a mark nobody gave.

The target and the cut-offs are what faculty entered in the plan. Without them, or without results, there is no figure at
all: None, never 0. PO and PSO attainment starts from these levels: programme_attainment.py."""
from math import fsum
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import content_lock, course_plans, review_service, student_portal, upload_pause
from backend.app.services.review_service import PublishedAnswer, PublishedResult

SAME = 1e-9  # percentage points: 0.1 + 0.2 + 0.3 of 1 is 60 %, though not in floating point


def percent(part: float, whole: float) -> Optional[float]:
    return 100 * part / whole if whole > 0 else None


def shown(value: Optional[float]) -> Optional[float]:
    """Rounded for display only, after every comparison."""
    return None if value is None else round(value, 4)


def reaches(percentage: float, rule: Dict) -> bool:
    return percentage >= rule["target_percent"] - SAME


def _level(share: float, rule: Dict) -> int:
    return sum(share >= rule[f"level{n}_percent"] - SAME for n in (1, 2, 3))  # the cut-offs rise


def _figures(rule: Optional[Dict], questions: set, results: Iterable[PublishedResult]) -> Dict:
    """For the questions of one CO."""
    out = {"status": "calculated", "questions": len(questions), "no_maximum": None, "students": None, "reached": None, "share_percent": None, "level": None,
           "undecided": None}
    if rule is None:
        return {**out, "status": "rule_not_set"}
    if not questions:
        return {**out, "status": "no_questions"}
    answers: Dict = {}
    for result in results:
        answers.setdefault(result.submission.student_id, []).extend(
            a for a in result.answers if a.question.id in questions)
    decided = [a for a in answers.values() if all(x.final_marks is not None for x in a)]
    out["undecided"] = len(answers) - len(decided)
    percentages = [p for p in (percent_of_answers(a) for a in decided) if p is not None]
    out["no_maximum"] = len(decided) - len(percentages)  # their questions are out of 0: no percentage exists
    if not percentages:
        return {**out, "status": "no_data"}
    reached = sum(reaches(p, rule) for p in percentages)
    share = 100 * reached / len(percentages)
    return {**out, "students": len(percentages), "reached": reached, "share_percent": shown(share), "level": _level(share, rule)}


def percent_of_answers(answers: List[PublishedAnswer]) -> Optional[float]:
    return percent(fsum(a.final_marks for a in answers), fsum(a.max_marks for a in answers))


def of_plan(db: Session, plan: m.CoursePlan) -> Dict:
    rule, outcomes = course_plans.rule_of(plan), course_plans.outcomes_of(db, plan)
    covered = course_plans.covered_questions(db, plan)
    ids = course_plans.covered(plan)
    sheets = dict(db.execute(select(m.Submission.assessment_id, func.count(m.Submission.student_id.distinct()))
                             .where(m.Submission.assessment_id.in_(ids)).group_by(m.Submission.assessment_id)).all())
    results: Dict = {a.id: [] for a, _ in covered}
    for r in review_service.published_results(db, m.Submission.assessment_id.in_(ids)):
        if r.submission.assessment_id in results:
            results[r.submission.assessment_id].append(r)
    mapped: Dict = {o.id: {} for o in outcomes}  # {outcome: {assessment: its questions}}
    for a, questions in covered:
        for sq, outcome_id in questions:
            if outcome_id in mapped:
                mapped[outcome_id].setdefault(a.id, set()).add(sq.id)
    everything = [r for of_assessment in results.values() for r in of_assessment]
    return {
        "rule": rule, "results": len(everything),
        "outcomes": [{"id": str(o.id), "code": o.code, "description": o.description,
                      **_figures(rule, set().union(*mapped[o.id].values()), everything)} for o in outcomes],
        "assessments": [
            {"id": str(a.id), "title": a.title, "sheets": sheets.get(a.id, 0), "results": len(results[a.id]),
             "outcomes": [{"id": str(o.id), "code": o.code, **_figures(rule, mapped[o.id][a.id], results[a.id])}
                          for o in outcomes if a.id in mapped[o.id]],
             "unmapped_questions": [{"id": str(sq.id), "question": sq.full_id, "text": sq.text}
                                    for sq, outcome_id in questions if outcome_id is None]}
            for a, questions in covered],
    }


_RUNNING = ("PROCESSING", "EVALUATING")


def overview(db: Session, user_id) -> Dict:
    """Of the assessments this person is a member of. A sheet waits for a person unless its result is published or the
    software is at work on it."""
    assessments = select(m.AssessmentMember.assessment_id).where(m.AssessmentMember.user_id == user_id)
    waiting = to_publish = 0
    percentages = []
    for status, published, final_total, max_total in db.execute(
            select(m.Submission.status, m.AssessmentResult.published, m.AssessmentResult.final_total, m.AssessmentResult.max_total)
            .outerjoin(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id)
            .where(m.Submission.assessment_id.in_(assessments), review_service.is_current())):
        if published:
            percentages.append(None if final_total is None else percent(final_total, max_total))
        elif status not in _RUNNING:
            waiting += 1
            to_publish += status == "FINAL"
    known = [p for p in percentages if p is not None]
    return {"assessments": db.scalar(select(func.count()).select_from(assessments.subquery())), "sheets_waiting": waiting,
            "waiting_to_publish": to_publish, "results_published": len(percentages),
            "mean_percent": shown(fsum(known) / len(known)) if known else None}


def progress(db: Session, user: m.User) -> Dict:
    """This student's own published results, oldest sheet first. Nothing says that other marks exist."""
    student = student_portal.student_of(db, user)
    if student is None:
        return {"results": []}
    results = review_service.published_results(db, m.Submission.student_id == student.id)
    named = {a.id: (a.title, subject) for a, subject in db.execute(
        select(m.Assessment, m.Subject.name).join(m.Subject, m.Subject.id == m.Assessment.subject_id)
        .where(m.Assessment.id.in_([r.submission.assessment_id for r in results])))}
    return {"results": [_progress_view(r, *named[r.submission.assessment_id]) for r in results]}


def _progress_view(r: PublishedResult, title: str, subject: str) -> Dict:
    return {
        "assessment_id": str(r.submission.assessment_id), "assessment": title, "subject": subject,
        "submitted_at": upload_pause.aware(r.submission.created_at).isoformat(), "final_total": r.final_total, "max_total": r.max_total,
        "percent": None if r.final_total is None else shown(percent(r.final_total, r.max_total)),
        "questions": [{"question": a.question.full_id, "question_text": a.question.text, "final_marks": a.final_marks, "max_marks": a.max_marks,
                       "percent": None if a.final_marks is None else shown(percent(a.final_marks, a.max_marks))}
                      for a in sorted(r.answers, key=lambda a: content_lock.natural(a.question.full_id))],
    }
