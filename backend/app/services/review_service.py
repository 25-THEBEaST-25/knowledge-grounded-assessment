"""Human review (OSM-style) + submission roll-up. AI results are never overwritten:
reviews are append-only and the latest one defines the final marks."""
import json
import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.orm import Session, aliased, selectinload

from backend.app.db import models as m
from backend.app.services import audit, content_lock, replacements, text_evaluator
from backend.app.services import student_notices as notices
from backend.app.services.visible_text import has_visible_text


class ReviewError(ValueError):
    pass


class ReviewConflictError(ReviewError):
    """Refused because the answer sheet is being processed again (the API answers 409)."""


class PublishedResultLockedError(ReviewConflictError):
    """Refused because the result is published (the API answers 409). Corrections need an explicit unpublish."""


PUBLISHED_LOCKED_ERROR = (
    "This result is published, so its answers and marks are locked. To correct it, unpublish it with a reason, "
    "make the correction, then publish it again.")
UNPUBLISH_REASON_MAX = 500


def refuse_if_published(db: Session, submission_id) -> None:
    """Every operation that can change a submission's answers, evaluation or marks calls this AFTER it has taken the
    submission row (its compare-and-set, or _hold_submission), in the same transaction. Publishing and unpublishing
    take the same row first, so the published flag read here cannot change before this transaction commits."""
    published = db.scalar(select(m.AssessmentResult.published).where(m.AssessmentResult.submission_id == submission_id))
    if published:
        raise PublishedResultLockedError(PUBLISHED_LOCKED_ERROR)
    replacements.refuse_if_replaced(db, submission_id)


def _hold_submission(db: Session, submission_id) -> None:
    """Take the submission row (PostgreSQL row lock / SQLite write lock) until commit, without changing it."""
    held = db.execute(
        update(m.Submission)
        .where(m.Submission.id == submission_id)
        .values(status=m.Submission.status)
        .execution_options(synchronize_session=False)
    ).rowcount
    if held != 1:
        raise ReviewError("no result to publish")


def hold_assessment(db: Session, assessment_id) -> str:
    """Take the assessment row until commit, without changing it, and return its committed status. Withdrawing or giving
    approval writes this row too, so the approvals read after this call cannot change before this transaction ends.
    Always taken after the submission row, never before it."""
    db.execute(update(m.Assessment).where(m.Assessment.id == assessment_id).values(status=m.Assessment.status)
               .execution_options(synchronize_session=False))
    return db.scalar(select(m.Assessment.status).where(m.Assessment.id == assessment_id))


def missing_answers(db: Session, submission_id) -> List[str]:
    """Approved questions that have no answer row on this sheet, not even an empty one: they were approved after the
    sheet was read, or their answer was dropped by the defect that test_lost_answers.py describes."""
    has_row = select(m.StudentResponse.id).where(m.StudentResponse.submission_id == submission_id,
                                                 m.StudentResponse.subquestion_id == m.SubQuestion.id).exists()
    return list(db.scalars(
        select(m.SubQuestion.full_id).join(m.Question).join(m.Submission, m.Submission.assessment_id == m.Question.assessment_id)
        .where(m.Submission.id == submission_id, m.SubQuestion.approved.is_(True), ~has_row)
        .order_by(m.SubQuestion.full_id)))


def unapproved_questions(db: Session, submission_id) -> List[str]:
    """Questions answered on this sheet that were changed and wait for approval."""
    return list(db.scalars(
        select(m.SubQuestion.full_id).join(m.StudentResponse, m.StudentResponse.subquestion_id == m.SubQuestion.id)
        .where(m.StudentResponse.submission_id == submission_id, m.SubQuestion.approved.is_(False))
        .order_by(m.SubQuestion.full_id)))


def _refuse_incomplete_paper(db: Session, submission_id) -> None:
    """The questions a student is marked on are exactly the approved ones: none missing, none unapproved."""
    hold_assessment(db, db.scalar(select(m.Submission.assessment_id).where(m.Submission.id == submission_id)))
    unapproved = unapproved_questions(db, submission_id)
    if unapproved:
        raise ReviewConflictError(f"Not published: {', '.join(unapproved)} was changed and is waiting for approval. "
                                  "Approve the assessment, check the marks, then publish.")
    missing = missing_answers(db, submission_id)
    if missing:
        raise ReviewConflictError(f"Not published: the answer to {', '.join(missing)} was never read from this sheet. "
                                  "Read the missing answers on the assessment page, review them, then publish.")


REVIEW_DURING_PROCESSING_ERROR = (
    "Review not saved: the answer sheet is being processed again right now, which replaces this answer. Wait "
    "until processing finishes, then confirm the OCR, evaluate and review the new answers.")


def _hold_submission_unless_processing(db: Session, submission_id) -> None:
    """Refuse while the submission is PROCESSING (a reprocess would delete the review with its answer).
    The fast read never waits on a lock; the compare-and-set then takes the submission row (PostgreSQL row
    lock / SQLite write lock) until commit, so a processing claim either committed first and this matches
    nothing, or waits for this review and then sees it (submission_service.claim_processing)."""
    if db.scalar(select(m.Submission.status).where(m.Submission.id == submission_id)) == "PROCESSING":
        raise ReviewConflictError(REVIEW_DURING_PROCESSING_ERROR)
    held = db.execute(
        update(m.Submission)
        .where(m.Submission.id == submission_id, m.Submission.status != "PROCESSING")
        .values(status=m.Submission.status)  # no change: only takes the row
        .execution_options(synchronize_session=False)
    ).rowcount
    if held != 1:
        raise ReviewConflictError(REVIEW_DURING_PROCESSING_ERROR)


def latest_review(db: Session, response_id) -> Optional[m.HumanReview]:
    return (db.query(m.HumanReview).filter_by(response_id=response_id)
            .order_by(m.HumanReview.created_at.desc(), m.HumanReview.id.desc()).first())


# Option for a query of many questions whose question_maximum() is needed: otherwise each asks for its rubric.
WITH_RUBRICS = selectinload(m.SubQuestion.rubric).selectinload(m.Rubric.criteria)


def question_maximum(sq: m.SubQuestion) -> Optional[float]:
    """What an answer to this question is out of: the maximum it states, else the total of its rubric. Never read from an
    evaluation, which can fail, propose nothing or not have run yet. None if the question has neither."""
    if sq.max_marks is not None:
        return sq.max_marks
    return round(sum(c.max_marks for c in sq.rubric.criteria), 4) if sq.rubric and sq.rubric.criteria else None


def review_counts(review: m.HumanReview, max_marks: float) -> bool:
    """Whether a review still decides the marks. It does not once the question's maximum differs from the one it was
    given out of: 4 of 4 is impossible out of 3, and 2 of 4 is another judgement than 2 of 3. A review from before the
    maximum was recorded counts while its marks fit."""
    if review.max_marks is not None and abs(review.max_marks - max_marks) > 1e-9:
        return False
    return -1e-9 <= review.final_marks <= max_marks + 1e-9


def response_marks(db: Session, resp: m.StudentResponse) -> Dict:
    """`final_marks` and `reviewed` come from the latest review, if it counts for the current maximum. One that no
    longer does is given as `review_outdated`; it is never converted or removed."""
    scores = db.query(m.CriterionScore).filter_by(response_id=resp.id).all()
    sq = db.get(m.SubQuestion, resp.subquestion_id)
    # The question's own maximum, whether the AI marked the answer or not. A rubric that adds up to less than a stated one
    # limits what the AI can propose, not what the answer is out of.
    max_marks = question_maximum(sq) or 0.0
    # AI marks exist only after a successful evaluation of the current text. A failed, blocked or missing evaluation
    # has none (None), never 0: a person must decide those marks.
    plan = current_plan(db, resp.id)
    awarded = round(sum(s.awarded for s in scores), 4) if scores and _proposes_marks(plan) else None
    ai = None if awarded is None else min(awarded, max_marks)
    review = latest_review(db, resp.id)
    counts = review is not None and review_counts(review, max_marks)
    conf = round(sum(s.confidence for s in scores) / len(scores), 4) if scores else 0.0
    return {"ai_marks": ai, "max_marks": max_marks, "final_marks": review.final_marks if counts else None,
            "ai_marks_before_limit": awarded if awarded is not None and awarded > max_marks + 1e-9 else None,
            "review_outdated": ({"final_marks": review.final_marks, "max_marks": review.max_marks}
                                if review is not None and not counts else None),
            "ai_outdated": outdated_inputs(db, plan, sq) if awarded is not None or differing_criteria(plan) else [],
            "reviewed": counts, "evaluator_confidence": conf,
            "overall_confidence": round(min(resp.ocr_confidence, resp.mapping_confidence, conf), 4)}


def has_model_answer(sq: m.SubQuestion) -> bool:
    return sq.model_answer is not None and has_visible_text(sq.model_answer.text)


def _maxima_as_published(questions: Dict, by_score: Dict, max_total: float) -> Dict:
    """What each answer of a published result is out of, by response id, as it was published. Results from before the
    question's own maximum always counted may have used a smaller one instead; their stored total tells. They stay as the
    student saw them until someone unpublishes them (`check-marks` lists them).

    `questions`: the question of each answer; `by_score`: the total of its criterion scores' maxima, if the AI scored it.
    The rules of the versions so far, latest first. No rule gives an answer more than a later one does, so the first
    whose sum is the published total is the one that was used."""
    now = {rid: question_maximum(sq) or 0.0 for rid, sq in questions.items()}
    # Without a stated maximum it came from the scores: 0 for an answer the AI had not scored.
    stated = {rid: sq.max_marks if sq.max_marks is not None else by_score.get(rid, 0.0) for rid, sq in questions.items()}
    # Before that, a smaller rubric total won over the stated maximum.
    smaller = {rid: min(by_score.get(rid, maximum), maximum) for rid, maximum in stated.items()}
    return next((maxima for maxima in (now, stated, smaller) if abs(sum(maxima.values()) - max_total) < 1e-3), stated)


# ---------- published marks of many students at once ----------
@dataclass(frozen=True)
class PublishedAnswer:
    question: m.SubQuestion
    final_marks: Optional[float]  # None: a very old result in which nobody decided them
    max_marks: float
    response_id: Optional[uuid.UUID] = None


@dataclass
class PublishedResult:
    submission: m.Submission
    final_total: Optional[float]
    max_total: float
    answers: List[PublishedAnswer]


def is_current() -> ColumnElement:
    """Condition on submissions: the sheet that counts, the last one of its student in its assessment, as
    replacements.sheets() orders them. An earlier one never counts, not even if it was published in a version that allowed two."""
    later = aliased(m.Submission)
    return ~select(later.id).where(
        later.assessment_id == m.Submission.assessment_id, later.student_id == m.Submission.student_id,
        or_(later.created_at > m.Submission.created_at, and_(later.created_at == m.Submission.created_at, later.id > m.Submission.id)),
    ).exists()


def published_results(db: Session, *which, replaced_too: bool = False) -> List[PublishedResult]:
    """Published results of current sheets, by the time the sheet was uploaded, with every answer's marks as the student sees
    them. `which`: conditions on submissions. `replaced_too`: also those of earlier sheets, which never count but which a
    version that allowed two may have published. The number of queries is the same for one student and for a whole class.
    Each query asks for published results itself, so marks of one that is unpublished meanwhile are never read."""
    shown = select(m.Submission.id).join(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id).where(
        m.AssessmentResult.published.is_(True), *([] if replaced_too else [is_current()]), *which)
    out = {sub.id: PublishedResult(sub, final_total, max_total, []) for sub, final_total, max_total in db.execute(
        select(m.Submission, m.AssessmentResult.final_total, m.AssessmentResult.max_total)
        .join(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id)
        .where(m.Submission.id.in_(shown)).order_by(m.Submission.created_at, m.Submission.id))}
    by_score = dict(db.execute(
        select(m.CriterionScore.response_id, func.sum(m.CriterionScore.max_marks))
        .join(m.StudentResponse, m.StudentResponse.id == m.CriterionScore.response_id)
        .where(m.StudentResponse.submission_id.in_(shown)).group_by(m.CriterionScore.response_id)).all())
    final = dict(db.execute(  # in this order the latest review of an answer is the one that stays: latest_review()
        select(m.HumanReview.response_id, m.HumanReview.final_marks)
        .join(m.StudentResponse, m.StudentResponse.id == m.HumanReview.response_id)
        .where(m.StudentResponse.submission_id.in_(shown)).order_by(m.HumanReview.created_at, m.HumanReview.id)).all())
    answers: Dict = {}
    for submission_id, response_id, question in db.execute(
            select(m.StudentResponse.submission_id, m.StudentResponse.id, m.SubQuestion)
            .join(m.SubQuestion, m.SubQuestion.id == m.StudentResponse.subquestion_id)
            .where(m.StudentResponse.submission_id.in_(shown)).options(WITH_RUBRICS)):
        answers.setdefault(submission_id, {})[response_id] = question
    for submission_id, questions in answers.items():
        if submission_id not in out:
            continue
        maxima = _maxima_as_published(questions, by_score, out[submission_id].max_total)
        out[submission_id].answers = [PublishedAnswer(q, final.get(rid), maxima[rid], rid) for rid, q in questions.items()]
    return list(out.values())


def published_comments(db: Session, *which) -> Dict:
    """The comment of the latest review of every answer with a published result, by response id."""
    return dict(db.execute(
        select(m.HumanReview.response_id, m.HumanReview.comment)
        .join(m.StudentResponse, m.StudentResponse.id == m.HumanReview.response_id)
        .join(m.Submission, m.Submission.id == m.StudentResponse.submission_id)
        .join(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id)
        .where(m.AssessmentResult.published.is_(True), *which).order_by(m.HumanReview.created_at, m.HumanReview.id)).all())


def current_plan(db: Session, response_id) -> Optional[m.EvaluationPlan]:
    return db.query(m.EvaluationPlan).filter_by(response_id=response_id, superseded=False).first()


def _proposes_marks(plan: Optional[m.EvaluationPlan]) -> bool:
    """True only when an evaluator judged the current text. A FAILED plan (provider error, timeout, quota, malformed
    output, or blocked by a missing answer or rubric) proposes nothing, and neither does a DONE one whose only evaluators
    are missing or switched off (a calculation, code, a drawing), whose option could not be read, or whose two readings differ: it is never read as 0 marks."""
    return (plan is not None and plan.status == "DONE" and any(t.status == "DONE" for t in plan.tasks)
            and not recorded_differences(plan))


def recorded_differences(plan: Optional[m.EvaluationPlan]) -> List[str]:
    """The criteria on which the two readings of this evaluation differed, as the consensus judge recorded them. Empty when
    they agreed, and for an evaluation with one reading."""
    return sorted({code for t in (plan.tasks if plan else ()) for code in (t.input_ref or {}).get("readings_differ") or ()})


def differing_criteria(plan: Optional[m.EvaluationPlan]) -> List[str]:
    """The same for an evaluation of the current text: a corrected answer has to be read again first."""
    return recorded_differences(plan) if plan is not None and plan.status == "DONE" else []


def without_evaluator(plan: Optional[m.EvaluationPlan]) -> bool:
    """The evaluation finished, but there is no AI evaluator for this type of answer."""
    return plan is not None and plan.status == "DONE" and not any(t.status == "DONE" for t in plan.tasks)


def fingerprints(sq: m.SubQuestion) -> Dict[str, str]:
    """What an answer is judged against, as recorded with each evaluation. The rubric is not in it: once an
    evaluation used it, it cannot be replaced (a person may have marked without one: texts_version). A changed maximum is review_counts()."""
    return {"question_sha256": text_evaluator.sha256(sq.text or ""),
            "model_answer_sha256": text_evaluator.sha256(sq.model_answer.text if sq.model_answer else "")}


_INPUTS = {"question_sha256": "question", "model_answer_sha256": "model answer"}


def texts_version(sq: m.SubQuestion, resp: m.StudentResponse) -> str:
    """Identifies the texts a person decides marks from: the question, its model answer, the criteria and the answer. The
    review page sends it back with the review."""
    criteria = json.dumps(criteria_of(sq), sort_keys=True)
    return text_evaluator.sha256("".join([*fingerprints(sq).values(), text_evaluator.sha256(criteria),
                                          text_evaluator.sha256(resp.text or "")]))


def criteria_of(sq: m.SubQuestion) -> List[Dict]:
    """The rubric as the audit log records it (materials_service)."""
    return [{"code": c.code, "description": c.description, "max_marks": c.max_marks, "partial_credit": c.partial_credit}
            for c in sq.rubric.criteria] if sq.rubric else []


def outdated_inputs(db: Session, plan: Optional[m.EvaluationPlan], sq: m.SubQuestion) -> List[str]:
    """Which of the texts the evaluation used were changed since: "question", "model answer". Evaluations from before the
    question was recorded are compared by their model answer only."""
    if plan is None:
        return []
    ids = [t.id for t in plan.tasks]
    raw = db.scalars(select(m.EvaluationResult.raw_output).where(m.EvaluationResult.task_id.in_(ids))) if ids else ()
    used = {k: v for source in (*((r or {}).get("provenance") or {} for r in raw), *(t.input_ref or {} for t in plan.tasks))
            for k, v in source.items() if k in _INPUTS}
    now = fingerprints(sq)
    return [name for key, name in _INPUTS.items() if used.get(key, now[key]) != now[key]]


def changed_since_review(db: Session, resp: m.StudentResponse, sq: m.SubQuestion, review: Optional[m.HumanReview]) -> List[str]:
    """Which texts read differently now than when a person decided these marks: "question", "model answer", "criteria", "answer".
    From the audit log, which holds the earlier text of every change (question material: since real edits are recorded). For the
    reviewer to see; for all but the criteria, publishing waits until a person decides these marks again."""
    if review is None:
        return []
    now = {"text": sq.text or "", "model_answer": sq.model_answer.text if sq.model_answer else None, "answer": resp.text,
           "criteria": criteria_of(sq)}
    documents = [str(i) for i in db.scalars(select(m.Document.id).where(m.Document.assessment_id == sq.question.assessment_id))]
    then: Dict = {}
    for row in db.scalars(select(m.AuditLog).where(m.AuditLog.created_at > review.created_at, or_(
            and_(m.AuditLog.action == "subquestion.edited", m.AuditLog.entity_id == str(sq.id)),
            and_(m.AuditLog.action == "document.uploaded", m.AuditLog.entity_id.in_(documents)),
            and_(m.AuditLog.action == "response.text_corrected", m.AuditLog.entity_id == str(resp.id)),
    )).order_by(m.AuditLog.created_at)):
        payload = row.payload or {}
        if row.action == "response.text_corrected":
            then.setdefault("answer", payload.get("previous_text"))
            continue
        changes = payload.get("changes") or {}
        for key, change in (changes if row.action == "subquestion.edited" else changes.get(sq.full_id) or {}).items():
            then.setdefault(key, change["from"])  # the first change after the review started from what it saw
    names = {"text": "question", "model_answer": "model answer", "criteria": "criteria", "answer": "answer"}
    return [name for key, name in names.items() if key in then and then[key] != now[key]]


def failed_evaluation_reason(db: Session, response_id) -> Optional[str]:
    """Why the current evaluation proposed no marks, for the reviewer; None when it succeeded or never ran."""
    plan = current_plan(db, response_id)
    if plan is None or plan.status != "FAILED":
        return None
    errors = [t.error for t in plan.tasks if t.status == "FAILED" and t.error]
    return errors[0] if errors else "The AI evaluation failed."


def recompute_submission_result(db: Session, submission_id) -> m.AssessmentResult:
    sub = db.get(m.Submission, submission_id)
    resps = db.query(m.StudentResponse).filter_by(submission_id=submission_id).all()
    rows = [response_marks(db, r) for r in resps]
    proposals = [r["ai_marks"] for r in rows]
    ai_total = round(sum(proposals), 4) if rows and None not in proposals else None  # no partial AI totals
    max_total = round(sum(r["max_marks"] for r in rows), 4)
    all_reviewed = bool(rows) and all(r["reviewed"] for r in rows)
    some_reviewed = any(r["reviewed"] for r in rows)
    flags = sorted({f for r in resps for f in (r.review_reasons or [])})
    res = db.query(m.AssessmentResult).filter_by(submission_id=submission_id).first()
    if res is None:
        res = m.AssessmentResult(submission_id=submission_id)
        db.add(res)
    if res.published:  # backstop: callers refuse first (refuse_if_published); a published result never changes
        raise PublishedResultLockedError(PUBLISHED_LOCKED_ERROR)
    res.ai_total, res.max_total = ai_total, max_total
    res.final_total = round(sum(r["final_marks"] for r in rows), 4) if all_reviewed else None
    res.overall_confidence = min((r["overall_confidence"] for r in rows), default=0.0)
    res.status = "FINAL" if all_reviewed else ("UNDER_REVIEW" if some_reviewed else "AI_PROPOSED")
    res.review_required = not all_reviewed  # AI marks are proposals until faculty review completes
    res.flags = flags
    if sub.status != "EVALUATING":  # a running evaluation holds its claim until it ends (submission_service)
        sub.status = "FINAL" if all_reviewed else "NEEDS_REVIEW"
    db.flush()
    return res


def record_review(db: Session, response_id, *, reviewer: str, action: str, final_marks: Optional[float],
                  comment: str = "", max_marks: Optional[float] = None, ai_marks: Optional[float] = None,
                  shown_texts: Optional[str] = None) -> m.HumanReview:
    """One transaction (caller commits): append review + audit row + recompute totals. `max_marks`, `ai_marks`,
    `shown_texts` (texts_version): what the reviewer was shown; marks decided out of another maximum or from other texts,
    and accepting other AI marks, are refused."""
    action = action.upper()
    if action not in {"ACCEPT", "MODIFY", "REJECT"}:
        raise ReviewError("action must be ACCEPT, MODIFY or REJECT")
    resp = db.get(m.StudentResponse, response_id)
    if resp is None:
        raise ReviewError("response not found")
    marks = response_marks(db, resp)
    decided_from = shown_texts or texts_version(db.get(m.SubQuestion, resp.subquestion_id), resp)
    ai, cap = marks["ai_marks"], marks["max_marks"]
    has_proposal = ai is not None
    if action == "ACCEPT":
        sq = db.get(m.SubQuestion, resp.subquestion_id)
        if has_proposal and not has_model_answer(sq):
            raise ReviewError(f"the AI marks cannot be accepted: the model answer of {sq.full_id} is empty, so they were "
                              "compared with nothing. Write it, approve and evaluate again, or decide the marks "
                              "yourself with MODIFY or REJECT and a comment")
        if not has_proposal:
            reason = failed_evaluation_reason(db, resp.id)
            if reason:
                raise ReviewError(f"there are no AI marks to accept: the AI evaluation of this answer failed ({reason}). "
                                  "Evaluate it again, or decide the marks yourself with MODIFY or REJECT and a comment")
            differing = differing_criteria(current_plan(db, resp.id))
            if differing:
                raise ReviewError(f"there are no AI marks to accept: the two AI readings of this answer differ on "
                                  f"{', '.join(differing)}. Compare them, then decide the marks yourself with MODIFY or REJECT "
                                  "and a comment")
            if without_evaluator(current_plan(db, resp.id)):
                raise ReviewError("there are no AI marks to accept: there is no AI evaluator for this type of answer. Decide "
                                  "the marks yourself with MODIFY or REJECT and a comment")
            raise ReviewError("there are no AI marks to accept: this answer has not been evaluated since its text "
                              "was extracted or corrected. Evaluate it first, or set the marks with MODIFY")
        if marks["ai_outdated"]:
            raise ReviewError(f"the AI marks cannot be accepted: the {' and the '.join(marks['ai_outdated'])} changed after "
                              "the AI evaluated this answer. Evaluate it again, or decide the marks yourself with MODIFY or "
                              "REJECT and a comment")
        if ai_marks is not None:
            _refuse_other_proposal(ai_marks, ai)
        final = ai
    else:
        sq = db.get(m.SubQuestion, resp.subquestion_id)
        if question_maximum(sq) is None:
            raise ReviewError(f"{sq.full_id} has no maximum marks and no rubric, so there is nothing to give marks out of. "
                              "Set its maximum marks or write its rubric, approve the assessment, then decide the marks")
        if final_marks is None and action == "MODIFY":
            raise ReviewError("final_marks is required to modify")
        final = 0.0 if final_marks is None else float(final_marks)
        if action == "MODIFY" and has_proposal and not marks["ai_outdated"] and abs(final - ai) < 1e-9:
            raise ReviewError("modified marks equal the AI proposal; use ACCEPT")
        if action in {"MODIFY", "REJECT"} and not comment.strip():
            raise ReviewError("a comment/reason is required to modify or reject")
    _refuse_other_maximum(max_marks, cap)
    if not 0 <= final <= cap + 1e-9:
        raise ReviewError(f"final_marks must be between 0 and {cap:g}")
    _hold_submission_unless_processing(db, resp.submission_id)
    # Question material changes under the assessment row: held, a change is either seen below or comes after this review,
    # and changed_since_review() then finds it.
    hold_assessment(db, db.scalar(select(m.Submission.assessment_id).where(m.Submission.id == resp.submission_id)))
    refuse_if_published(db, resp.submission_id)
    # An evaluation locks the answer's row, not the submission's, while it stores its marks: wait for that step, so that the
    # marks read below are the ones this review will stand beside. key_share: but do not wait while it asks the AI provider,
    # when it only refers to the row. Taken after the submission, as a correction does.
    db.refresh(resp, with_for_update={"key_share": True})
    sq = db.get(m.SubQuestion, resp.subquestion_id)
    db.refresh(sq, attribute_names=["max_marks", "text", "model_answer"])
    if sq.model_answer is not None:
        db.refresh(sq.model_answer, attribute_names=["text"])
    now = response_marks(db, resp)
    _refuse_other_maximum(cap, now["max_marks"])
    if action == "ACCEPT":  # evaluated again or corrected meanwhile
        _refuse_other_proposal(ai, now["ai_marks"])
    if texts_version(sq, resp) != decided_from:
        raise ReviewConflictError(f"Review not saved: the question, the model answer or the answer's text of {sq.full_id} "
                                  "changed after it was shown to you. Reload the page, read it again and decide the marks.")
    review = m.HumanReview(response_id=resp.id, reviewer=str(reviewer), reviewer_user_id=audit.user_id_of(reviewer),
                           action=action, ai_marks=ai, final_marks=final, max_marks=now["max_marks"], comment=comment.strip())
    db.add(review)
    audit.log(db, reviewer, f"review.{action.lower()}", "student_response", resp.id,
              {"ai_marks": ai, "final_marks": final, "comment": comment.strip()})
    db.flush()
    recompute_submission_result(db, resp.submission_id)
    return review


def _refuse_other_maximum(decided_out_of: Optional[float], now: float) -> None:
    if decided_out_of is not None and abs(decided_out_of - now) > 1e-9:
        raise ReviewConflictError(f"Review not saved: this question is now out of {now:g} marks, not {decided_out_of:g}. "
                                  "Reload the page and decide the marks again.")


def _refuse_other_proposal(accepted: float, now: Optional[float]) -> None:
    if now is None or abs(accepted - now) > 1e-9:
        what = ("this answer was corrected or evaluated again and has no AI marks to accept now" if now is None else
                f"this answer was evaluated again and the AI now proposes {now:g} marks, not {accepted:g}")
        raise ReviewConflictError(f"Review not saved: {what}. Reload the page and decide the marks again.")


def _current_result(db: Session, submission_id) -> Optional[m.AssessmentResult]:
    """Read after _hold_submission: populate_existing so the values are the committed ones, not a stale copy."""
    return db.execute(select(m.AssessmentResult).where(m.AssessmentResult.submission_id == submission_id)
                      .execution_options(populate_existing=True)).scalar_one_or_none()


def _last_unpublish(db: Session, res: m.AssessmentResult) -> Optional[m.AuditLog]:
    return (db.query(m.AuditLog).filter_by(entity="assessment_result", entity_id=str(res.id), action="result.unpublished")
            .order_by(m.AuditLog.created_at.desc()).first())


def publish_result(db: Session, submission_id, *, reviewer: str) -> m.AssessmentResult:
    """Make the final marks visible to the student. Publishing an already published result changes nothing and
    records nothing. A result that was unpublished for a correction is recorded as result.republished, with the total
    it had when it was unpublished."""
    _hold_submission(db, submission_id)
    res = _current_result(db, submission_id)
    if res is None:
        raise ReviewError("no result to publish")
    if res.published:
        return res
    status = db.scalar(select(m.Submission.status).where(m.Submission.id == submission_id))
    if status in ("PROCESSING", "EVALUATING"):
        raise ReviewConflictError("The answer sheet is being processed or evaluated right now; publish when it ends.")
    hold_assessment(db, db.scalar(select(m.Submission.assessment_id).where(m.Submission.id == submission_id)))
    replacements.refuse_publishing(db, submission_id)
    if res.status != "FINAL":
        raise ReviewError("every question must be reviewed by faculty before publishing")
    _refuse_incomplete_paper(db, submission_id)
    _refuse_without_maximum(db, submission_id)
    _refuse_outdated_marks(db, submission_id)
    _refuse_without_model_answer(db, submission_id)
    _refuse_changed_texts(db, submission_id)
    content_lock.hold(db, db.scalar(select(m.Submission.assessment_id).where(m.Submission.id == submission_id)))
    res.published = True  # from here on the questions are locked too (content_lock)
    previous = _last_unpublish(db, res)
    if previous is None:
        audit.log(db, reviewer, "result.published", "assessment_result", res.id, {"final_total": res.final_total})
    else:
        audit.log(db, reviewer, "result.republished", "assessment_result", res.id,
                  {"final_total": res.final_total, "final_total_when_unpublished": (previous.payload or {}).get("final_total")})
    return res


def _answered_questions(db: Session, submission_id) -> List[m.SubQuestion]:
    return db.query(m.SubQuestion).join(m.StudentResponse, m.StudentResponse.subquestion_id == m.SubQuestion.id).filter(
        m.StudentResponse.submission_id == submission_id).all()


def _refuse_without_maximum(db: Session, submission_id) -> None:
    """Earlier versions let such an answer be rejected with 0 out of 0: the paper would look as if it had never had this
    question."""
    without = sorted(sq.full_id for sq in _answered_questions(db, submission_id) if question_maximum(sq) is None)
    if without:
        raise ReviewConflictError(f"Not published: {', '.join(without)} has no maximum marks and no rubric. Set the maximum marks "
                                  "or write the rubric, approve the assessment, check the marks, then publish.")


def _refuse_without_model_answer(db: Session, submission_id) -> None:
    """A question nobody wrote a model answer for adds no marks to a result a student sees."""
    without = sorted(sq.full_id for sq in _answered_questions(db, submission_id) if not has_model_answer(sq))
    if without:
        raise ReviewConflictError(f"Not published: the model answer of {', '.join(without)} is empty. Write it, approve the "
                                  "assessment, check the marks, then publish.")


def _refuse_changed_texts(db: Session, submission_id) -> None:
    """A person decided the marks from other texts than the present ones. They may stay the same, but a person must say so."""
    changed = []
    for resp in db.query(m.StudentResponse).filter_by(submission_id=submission_id):
        sq = db.get(m.SubQuestion, resp.subquestion_id)
        # A changed rubric is shown to the reviewer but holds nothing back: whether it should is not decided (docs/assessment-workflow.md).
        what = [x for x in changed_since_review(db, resp, sq, latest_review(db, resp.id)) if x != "criteria"]
        if what:
            changed.append(f"{sq.full_id} ({', '.join(what)})")
    if changed:
        raise ReviewConflictError(f"Not published: texts changed after the marks were decided: {', '.join(sorted(changed))}. "
                                  "Decide the marks of those answers again (they may stay the same), then publish.")


def _refuse_outdated_marks(db: Session, submission_id) -> None:
    """The backstop for every way a maximum or a stored total could have changed: the marks of each question fit its
    present maximum, and the totals shown to the student are the sums of those questions."""
    outdated = []
    for resp in db.query(m.StudentResponse).filter_by(submission_id=submission_id):
        marks = response_marks(db, resp)
        if marks["review_outdated"]:
            outdated.append(describe_outdated(db.get(m.SubQuestion, resp.subquestion_id).full_id, marks))
    if outdated:
        raise ReviewConflictError(f"Not published: the maximum marks changed after the review of {', '.join(sorted(outdated))}. "
                                  "Review those answers again, then publish.")
    if recompute_submission_result(db, submission_id).status != "FINAL":
        raise ReviewError("every question must be reviewed by faculty before publishing")


def describe_outdated(full_id: str, marks: Dict) -> str:
    old = marks["review_outdated"]
    before = "" if old["max_marks"] is None else f", given out of {old['max_marks']:g}"
    return f"{full_id} ({old['final_marks']:g} out of {marks['max_marks']:g}{before})"


def impossible_results(db: Session) -> List[Dict]:
    """Read-only report: results whose marks no longer fit their questions, or whose stored totals are not the sums of
    their questions. Includes published ones, which are never changed automatically."""
    out = []
    for res in db.query(m.AssessmentResult).order_by(m.AssessmentResult.created_at):
        problems, final, maximum, complete = [], 0.0, 0.0, True
        for resp in db.query(m.StudentResponse).filter_by(submission_id=res.submission_id):
            marks, review = response_marks(db, resp), latest_review(db, resp.id)
            if marks["review_outdated"]:
                problems.append(describe_outdated(db.get(m.SubQuestion, resp.subquestion_id).full_id, marks))
            final, maximum = final + (review.final_marks if review else 0.0), maximum + marks["max_marks"]
            complete = complete and review is not None
        if res.final_total is not None and complete and (abs(res.final_total - final) > 1e-3 or abs(res.max_total - maximum) > 1e-3):
            problems.append(f"stored total {res.final_total:g} out of {res.max_total:g}, questions add up to {final:g} out of {maximum:g}")
        if problems:
            out.append({"submission_id": str(res.submission_id), "published": bool(res.published), "problems": sorted(problems)})
    return out


def students_with_several_published(db: Session) -> List[Dict]:
    """Read-only report: students who see more than one published result in an assessment. Earlier versions allowed it; since
    then publishing a second one is refused (replacements.refuse_publishing). Which one counts is the owner's decision."""
    sheets: Dict = {}
    for sub in db.query(m.Submission).join(m.AssessmentResult, m.AssessmentResult.submission_id == m.Submission.id).filter(
            m.AssessmentResult.published.is_(True)).order_by(m.Submission.created_at, m.Submission.id):
        sheets.setdefault((sub.assessment_id, sub.student_id), []).append(str(sub.id))
    return [{"assessment_id": str(assessment_id), "submission_ids": ids} for (assessment_id, _), ids in sheets.items() if len(ids) > 1]


def accepted_unjudged(db: Session, resp: m.StudentResponse) -> bool:
    """The final marks come from ACCEPT on an evaluation that judged nothing. Before failed evaluations, and answers
    without an AI evaluator, proposed nothing, that recorded 0 marks nobody decided."""
    review, plan = latest_review(db, resp.id), current_plan(db, resp.id)
    return (review is not None and review.action == "ACCEPT" and plan is not None
            and (plan.status == "FAILED" or without_evaluator(plan)))


def accepted_unjudged_answers(db: Session) -> List[Dict]:
    """Read-only report of all of them, published or not."""
    published = set(db.scalars(select(m.AssessmentResult.submission_id).where(m.AssessmentResult.published.is_(True))))
    return [{"submission_id": str(r.submission_id), "question": db.get(m.SubQuestion, r.subquestion_id).full_id,
             "published": r.submission_id in published}
            for r in db.query(m.StudentResponse).order_by(m.StudentResponse.created_at) if accepted_unjudged(db, r)]


# ---------- changing the maximum marks of a question ----------
MARKS_REASON_MAX = 500


def is_marked(db: Session, subquestion_id) -> bool:
    """Whether a person or the AI has marked any answer to this question."""
    of_question = select(m.StudentResponse.id).where(m.StudentResponse.subquestion_id == subquestion_id)
    return any(db.scalar(select(t.id).where(t.response_id.in_(of_question)).limit(1)) is not None
               for t in (m.HumanReview, m.CriterionScore))


def marked_questions(db: Session, assessment_id) -> set:
    """The ids of the assessment's questions for which is_marked() is true, with one query."""
    answer = select(m.StudentResponse.id).where(m.StudentResponse.subquestion_id == m.SubQuestion.id)
    return set(db.scalars(select(m.SubQuestion.id).join(m.Question).where(m.Question.assessment_id == assessment_id, or_(*(
        answer.where(select(t.id).where(t.response_id == m.StudentResponse.id).exists()).exists() for t in (m.HumanReview, m.CriterionScore))))))


def hold_submissions(db: Session, assessment_id) -> None:
    """Take every submission row of the assessment until commit, in id order, without changing it: reviewing, publishing,
    processing and evaluating take the same rows. Always before the assessment row, never after it, as publishing does."""
    of_assessment = m.Submission.assessment_id == assessment_id
    db.execute(select(m.Submission.id).where(of_assessment).order_by(m.Submission.id)
               .with_for_update(key_share=True))  # as an UPDATE does: a new row may still refer to a submission
    db.execute(update(m.Submission).where(of_assessment).values(status=m.Submission.status)  # SQLite has no row locks
               .execution_options(synchronize_session=False))


def change_max_marks(db: Session, sq: m.SubQuestion, new_max: float, *, reason: Optional[str], actor: str) -> None:
    """Change the maximum of a question (the caller checked the permission, and commits). Once it is marked: a reason is
    needed, no published result may contain it, and its reviews stop counting until a person decides them again. No review
    or mark is changed; one without a recorded maximum gets the one that was valid until now."""
    reason = (reason or "").strip()
    if len(reason) > MARKS_REASON_MAX:
        raise ReviewError(f"the reason must be at most {MARKS_REASON_MAX} characters")
    hold_submissions(db, sq.question.assessment_id)
    db.refresh(sq, attribute_names=["max_marks"])
    old_max = sq.max_marks
    if old_max is not None and abs(old_max - new_max) < 1e-9:
        return
    if not is_marked(db, sq.id):
        sq.max_marks = new_max
        return
    responses = db.query(m.StudentResponse).filter_by(subquestion_id=sq.id).all()
    sheets = sorted({r.submission_id for r in responses}, key=str)
    if db.scalar(select(m.AssessmentResult.id).where(m.AssessmentResult.submission_id.in_(sheets),
                                                    m.AssessmentResult.published.is_(True)).limit(1)):
        raise PublishedResultLockedError(f"The maximum marks of {sq.full_id} are part of a published result. Unpublish "
                                         "the results of this assessment with a reason first, then change them.")
    if not reason:
        raise ReviewError(f"Answers to {sq.full_id} are already marked. Give a reason for changing its maximum marks; "
                          "those answers must then be reviewed again.")
    to_review = 0
    for resp in responses:
        before = response_marks(db, resp)
        to_review += int(before["reviewed"] and abs(before["max_marks"] - new_max) > 1e-9)
        db.execute(update(m.HumanReview).where(m.HumanReview.response_id == resp.id, m.HumanReview.max_marks.is_(None))
                   .values(max_marks=before["max_marks"] if old_max is None else old_max)
                   .execution_options(synchronize_session="fetch"))
    sq.max_marks = new_max
    db.flush()
    for submission_id in sheets:
        status = db.scalar(select(m.Submission.status).where(m.Submission.id == submission_id))
        has_result = db.scalar(select(m.AssessmentResult.id).where(m.AssessmentResult.submission_id == submission_id))
        if has_result and status in _SETTLED:  # a running or failed reading or evaluation keeps its own status
            recompute_submission_result(db, submission_id)
    audit.log(db, actor, "subquestion.max_marks_changed", "subquestion", sq.id,
              {"subquestion": sq.full_id, "from": old_max, "to": new_max, "reason": reason,
               "answers_to_review_again": to_review, "submissions": [str(s) for s in sheets]})


_SETTLED = ("EXTRACTED", "EVALUATED", "NEEDS_REVIEW", "FINAL")


def unpublish_result(db: Session, submission_id, *, reviewer: str, reason: str, message: str) -> m.AssessmentResult:
    """Withdraw a published result so it can be corrected: the student no longer sees it until it is published again.
    Reviews and marks are kept exactly as they are; the reason and the total at this moment go to the audit log. The student
    gets a notice with `message`, never the reason, which is internal."""
    reason = (reason or "").strip()
    if not reason:
        raise ReviewError("a reason is required to unpublish a result")
    if len(reason) > UNPUBLISH_REASON_MAX:
        raise ReviewError(f"the reason must be at most {UNPUBLISH_REASON_MAX} characters")
    message = notices.clean_reason(message, "taking the result back")
    _hold_submission(db, submission_id)
    res = _current_result(db, submission_id)
    if res is None or not res.published:
        raise ReviewError("this result is not published")
    res.published = False
    audit.log(db, reviewer, "result.unpublished", "assessment_result", res.id,
              {"final_total": res.final_total, "reason": reason})
    sub = db.get(m.Submission, submission_id)
    notices.tell(db, sub.assessment_id, notices.RESULT_UNPUBLISHED, reason=message, students=[sub.student_id])
    return res
