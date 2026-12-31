"""Course plans: one faculty member's outcomes, CO-PO/PSO matrix, attainment rule, assessment weights, target levels and
question mapping for one subject in one term.

A plan is visible to its owner only; to everyone else it does not exist. It covers the assessments of its subject and its
term that its owner owns at this moment; a plan without a term covers those without one. That is asked at every reading, never stored: when an ownership ends, the assessment is out
of the plan at once, although its weight and the mappings of its questions stay (and count again if the ownership comes back).

Every change first takes the plan row until commit (_hold), so simultaneous edits of one plan run one after the other and
the audit log has the value each of them really replaced. The caller commits. What the tables themselves refuse is listed
in docs/architecture.md; the rest is checked here."""
import unicodedata
import uuid
from typing import Dict, List, Optional

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import audit, content_lock, review_service, terms
from backend.app.services.audit import Actor
from backend.app.services.visible_text import has_visible_text

SMALLEST_PERCENT = 0.01  # below it a typing error, and rounding would let a student with no marks reach the target
RULE_FIELDS = ("target_percent", "level1_percent", "level2_percent", "level3_percent")
SMALLEST_WEIGHT, LARGEST_WEIGHT = 0.01, 100
TARGET_FIELDS = ("co_target_level", "po_target_level")
MAX_LEVEL = 3
CODE_LIMIT, DESCRIPTION_LIMIT = 20, 2000


class PlanError(ValueError):
    """The request cannot be done as asked (the API answers 422)."""


class PlanConflict(ValueError):
    """Refused because of what is already there (the API answers 409)."""


class NotFound(LookupError):
    """Missing, or not the caller's: the two look the same (the API answers 404)."""


def _id(value, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise NotFound(f"{what} not found")


# ---------- which plan, which assessments ----------
def owned(db: Session, plan_id, user_id) -> m.CoursePlan:
    """The plan as it is stored now, if it is this person's."""
    plan = db.scalar(select(m.CoursePlan).where(m.CoursePlan.id == _id(plan_id, "Course plan"), m.CoursePlan.owner_user_id == user_id)
                     .execution_options(populate_existing=True))
    if plan is None:
        raise NotFound("Course plan not found")
    return plan


def _hold(db: Session, plan_id, actor: Actor) -> m.CoursePlan:
    """Take the plan row (PostgreSQL row lock / SQLite write lock) until commit, without changing it."""
    db.execute(update(m.CoursePlan).where(m.CoursePlan.id == _id(plan_id, "Course plan"), m.CoursePlan.owner_user_id == actor.user_id)
               .values(target_percent=m.CoursePlan.target_percent).execution_options(synchronize_session=False))
    return owned(db, plan_id, actor.user_id)


def owned_assessments(user_id) -> Select:
    """The ids of the assessments this person owns now. Graders have no plan rights over someone else's."""
    return select(m.AssessmentMember.assessment_id).where(m.AssessmentMember.user_id == user_id, m.AssessmentMember.role == "owner")


def covered(plan: m.CoursePlan) -> Select:
    """The ids of the assessments the plan covers now."""
    return _of_subject(plan).where(m.Assessment.term_key == plan.term_key)


def _of_subject(plan: m.CoursePlan) -> Select:
    return select(m.Assessment.id).where(m.Assessment.subject_id == plan.subject_id,
                                         m.Assessment.id.in_(owned_assessments(plan.owner_user_id)))


def left_out(db: Session, plan: m.CoursePlan) -> List[Dict]:
    """The owner's assessments of the subject that the plan does not cover because their term is another, oldest first."""
    rows = db.scalars(select(m.Assessment).where(m.Assessment.id.in_(_of_subject(plan)), m.Assessment.term_key != plan.term_key)
                      .order_by(m.Assessment.created_at, m.Assessment.id))
    return [{"id": str(a.id), "title": a.title, **terms.of(a)} for a in rows]


# ---------- reading ----------
def _subject(s: m.Subject) -> Dict:
    return {"id": str(s.id), "code": s.code, "name": s.name}


def rule_of(plan: m.CoursePlan) -> Optional[Dict]:
    """None until faculty have entered it: there are no default values."""
    return None if plan.target_percent is None else {f: getattr(plan, f) for f in RULE_FIELDS}


def targets_of(plan: m.CoursePlan) -> Dict[str, Optional[float]]:
    return {f: getattr(plan, f) for f in TARGET_FIELDS}


def weights_of(db: Session, plan: m.CoursePlan) -> Dict[uuid.UUID, float]:
    """{assessment: weight}, of the assessments the plan covers now."""
    return dict(db.execute(select(m.AssessmentWeight.assessment_id, m.AssessmentWeight.weight).where(
        m.AssessmentWeight.plan_id == plan.id, m.AssessmentWeight.assessment_id.in_(covered(plan)))).tuples().all())


def outcomes_of(db: Session, plan: m.CoursePlan) -> List[m.CourseOutcome]:
    return sorted(db.scalars(select(m.CourseOutcome).where(m.CourseOutcome.plan_id == plan.id)),
                  key=lambda o: content_lock.natural(o.code_key))


def programme_outcomes_of(db: Session, plan: m.CoursePlan) -> List[m.ProgrammeOutcome]:
    return sorted(db.scalars(select(m.ProgrammeOutcome).where(m.ProgrammeOutcome.plan_id == plan.id)),
                  key=lambda o: (o.kind, content_lock.natural(o.code_key)))


def mappings_of(db: Session, plan: m.CoursePlan) -> List[m.OutcomeMapping]:
    return list(db.scalars(select(m.OutcomeMapping).join(m.CourseOutcome, m.CourseOutcome.id == m.OutcomeMapping.course_outcome_id)
                           .where(m.CourseOutcome.plan_id == plan.id)))


def mine(db: Session, user_id) -> Dict:
    """The caller's plans, and the subjects of assessments they own that have none yet."""
    plans = db.execute(
        select(m.CoursePlan, m.Subject, func.count(m.CourseOutcome.id)).join(m.Subject, m.Subject.id == m.CoursePlan.subject_id)
        .outerjoin(m.CourseOutcome, m.CourseOutcome.plan_id == m.CoursePlan.id)
        .where(m.CoursePlan.owner_user_id == user_id).group_by(m.CoursePlan.id, m.Subject.id)
        .order_by(m.Subject.code, m.CoursePlan.term_key)).all()
    planned = [subject.id for _, subject, _ in plans]
    free = db.scalars(select(m.Subject).where(m.Subject.id.in_(_subjects_owned(user_id)), m.Subject.id.not_in(planned))
                      .order_by(m.Subject.code))
    return {"plans": [{"id": str(p.id), "subject": _subject(s), **terms.of(p), "outcomes": n, "rule_set": rule_of(p) is not None} for p, s, n in plans],
            "subjects_without_plan": [_subject(s) for s in free]}


def _subjects_owned(user_id) -> Select:
    return select(m.Assessment.subject_id).where(m.Assessment.id.in_(owned_assessments(user_id)))


def view(db: Session, plan: m.CoursePlan) -> Dict:
    outcomes, programme = outcomes_of(db, plan), programme_outcomes_of(db, plan)
    questions = dict(db.execute(
        select(m.QuestionOutcome.course_outcome_id, func.count()).join(m.SubQuestion, m.SubQuestion.id == m.QuestionOutcome.subquestion_id)
        .join(m.Question, m.Question.id == m.SubQuestion.question_id)
        .where(m.QuestionOutcome.plan_id == plan.id, m.Question.assessment_id.in_(covered(plan)))
        .group_by(m.QuestionOutcome.course_outcome_id)).all())
    row = {o.id: i for i, o in enumerate(outcomes)}
    column = {o.id: i for i, o in enumerate(programme)}
    cells = [x for x in mappings_of(db, plan) if x.course_outcome_id in row and x.programme_outcome_id in column]  # none added meanwhile
    cells.sort(key=lambda x: (row[x.course_outcome_id], column[x.programme_outcome_id]))
    return {
        "id": str(plan.id), "subject": _subject(db.get(m.Subject, plan.subject_id)), **terms.of(plan), "rule": rule_of(plan),
        "programme_id": plan.programme_id and str(plan.programme_id), "po_method": plan.po_method, "left_out": left_out(db, plan),
        **targets_of(plan), "weights": _by_id(weights_of(db, plan)),
        "outcomes": [{"id": str(o.id), "code": o.code, "description": o.description, "questions": questions.get(o.id, 0)} for o in outcomes],
        "programme_outcomes": [{"id": str(o.id), "kind": o.kind, "code": o.code, "description": o.description} for o in programme],
        "mappings": [{"course_outcome_id": str(x.course_outcome_id), "programme_outcome_id": str(x.programme_outcome_id),
                      "strength": x.strength} for x in cells],
    }


def covered_questions(db: Session, plan: m.CoursePlan) -> List[tuple[m.Assessment, List[tuple[m.SubQuestion, Optional[uuid.UUID]]]]]:
    """Every covered assessment, oldest first, with its questions in paper order and the CO each is mapped to, or None."""
    out = {a.id: (a, []) for a in db.scalars(select(m.Assessment).where(m.Assessment.id.in_(covered(plan)))
                                             .order_by(m.Assessment.created_at, m.Assessment.id))}
    for assessment_id, sq, outcome_id in db.execute(
            select(m.Question.assessment_id, m.SubQuestion, m.QuestionOutcome.course_outcome_id)
            .join(m.SubQuestion, m.SubQuestion.question_id == m.Question.id)
            .outerjoin(m.QuestionOutcome, (m.QuestionOutcome.subquestion_id == m.SubQuestion.id) & (m.QuestionOutcome.plan_id == plan.id))
            .where(m.Question.assessment_id.in_(covered(plan))).options(review_service.WITH_RUBRICS)):
        if assessment_id in out:
            out[assessment_id][1].append((sq, outcome_id))
    for _, questions in out.values():
        questions.sort(key=lambda x: content_lock.natural(x[0].full_id))
    return list(out.values())


def questions_view(db: Session, plan: m.CoursePlan) -> Dict:
    return {"assessments": [
        {"id": str(a.id), "title": a.title,
         "questions": [{"id": str(sq.id), "question": sq.full_id, "text": sq.text, "max_marks": review_service.question_maximum(sq),
                        "course_outcome_id": outcome_id and str(outcome_id)} for sq, outcome_id in questions]}
        for a, questions in covered_questions(db, plan)]}


# ---------- the plan and its rule ----------
def _log(db: Session, plan_id, actor: Actor, action: str, payload: Dict) -> None:
    """Outcomes and questions only: a plan holds nothing about a student, and neither does its history."""
    audit.log(db, actor, f"course_plan.{action}", "course_plan", plan_id, payload)


def _refuse_term_in_use(db: Session, subject: m.Subject, user_id, term: Dict, but=None) -> None:
    taken = db.scalar(select(m.CoursePlan).where(m.CoursePlan.subject_id == subject.id, m.CoursePlan.owner_user_id == user_id,
                                                 m.CoursePlan.term_key == m.term_key(**term)))
    if taken is not None and taken.id != but:
        when = terms.named(taken)
        raise PlanConflict(f"You already have a course plan for {subject.code}{f' in {when}' if when else ''}. Nothing was changed.")


def create(db: Session, actor: Actor, subject_id, academic_year: Optional[str] = None, semester: Optional[str] = None) -> m.CoursePlan:
    """For a subject the caller owns an assessment in. Others look like missing ones, so codes cannot be tested."""
    term = terms.clean(academic_year, semester)
    subject = db.scalar(select(m.Subject).where(m.Subject.id == _id(subject_id, "Subject"), m.Subject.id.in_(_subjects_owned(actor.user_id))))
    if subject is None:
        raise NotFound("Subject not found")
    _refuse_term_in_use(db, subject, actor.user_id, term)
    plan = m.CoursePlan(subject_id=subject.id, owner_user_id=actor.user_id, **term)
    db.add(plan)
    db.flush()
    _log(db, plan.id, actor, "created", {"subject": subject.code, **_given(term)})
    return plan


def _given(fields: Dict) -> Dict:
    return {f: value for f, value in fields.items() if value is not None}


def set_term(db: Session, plan_id, actor: Actor, academic_year: Optional[str], semester: Optional[str]) -> m.CoursePlan:
    """Which assessments the plan covers follows from it. Mappings of questions it then leaves out stay and count again with
    their term."""
    term = terms.clean(academic_year, semester)
    plan = _hold(db, plan_id, actor)
    before = terms.of(plan)
    if term != before:
        _refuse_term_in_use(db, db.get(m.Subject, plan.subject_id), actor.user_id, term, but=plan.id)
        plan.academic_year, plan.semester = term["academic_year"], term["semester"]
        db.flush()
        _log(db, plan.id, actor, "term_changed", {"from": before, "to": term})
    return plan


def set_programme(db: Session, plan_id, actor: Actor, programme_id) -> m.CoursePlan:
    """One of the caller's own programmes, or None."""
    plan = _hold(db, plan_id, actor)
    new = programme_id and db.scalar(select(m.Programme).where(m.Programme.id == _id(programme_id, "Programme"),
                                                               m.Programme.owner_user_id == actor.user_id))
    if programme_id is not None and not new:
        raise NotFound("Programme not found")
    old = plan.programme_id and db.get(m.Programme, plan.programme_id)
    if (old and old.id) != (new and new.id):
        plan.programme_id = new.id if new else None
        db.flush()
        _log(db, plan.id, actor, "programme_changed", {"from": old and old.name, "to": new.name if new else None})
    return plan


def set_method(db: Session, plan_id, actor: Actor, method: Optional[str]) -> m.CoursePlan:
    """How PO and PSO attainment is calculated, or None: not at all. Which is right is the college's policy, not ours."""
    if method is not None and method not in m.PO_METHODS:
        raise PlanError("Unknown method. Nothing was changed.")
    plan = _hold(db, plan_id, actor)
    before = plan.po_method
    if method != before:
        plan.po_method = method
        db.flush()
        _log(db, plan.id, actor, "po_method_changed", {"from": before, "to": method})
    return plan


def delete(db: Session, plan_id, actor: Actor) -> None:
    plan = _hold(db, plan_id, actor)
    outcomes, programme = outcomes_of(db, plan), programme_outcomes_of(db, plan)
    code = {o.id: o.code for o in (*outcomes, *programme)}
    programme_of = plan.programme_id and db.get(m.Programme, plan.programme_id).name
    _log(db, plan.id, actor, "deleted", {
        "subject": db.get(m.Subject, plan.subject_id).code, "rule": rule_of(plan),
        **_given({**terms.of(plan), "programme": programme_of, "po_method": plan.po_method, **targets_of(plan),
                  "weights": _by_id(_stored_weights(db, plan)) or None}),
        "outcomes": {o.code: o.description for o in outcomes}, "programme_outcomes": {o.code: o.description for o in programme},
        "mappings": [[code[x.course_outcome_id], code[x.programme_outcome_id], x.strength] for x in mappings_of(db, plan)],
        "questions": _mapped_questions(db, m.QuestionOutcome.plan_id == plan.id, with_outcome=True)})
    db.delete(plan)
    db.flush()


def _mapped_questions(db: Session, which, with_outcome: bool = False) -> List[Dict]:
    """For the audit row of what is removed with a plan or an outcome."""
    rows = db.execute(select(m.Question.assessment_id, m.SubQuestion.full_id, m.CourseOutcome.code)
                      .join(m.SubQuestion, m.SubQuestion.question_id == m.Question.id)
                      .join(m.QuestionOutcome, m.QuestionOutcome.subquestion_id == m.SubQuestion.id)
                      .join(m.CourseOutcome, m.CourseOutcome.id == m.QuestionOutcome.course_outcome_id)
                      .where(which).order_by(m.Question.assessment_id, m.SubQuestion.full_id))
    return [{"assessment_id": str(a), "question": q, **({"outcome": code} if with_outcome else {})} for a, q, code in rows]


def set_rule(db: Session, plan_id, actor: Actor, rule: Optional[Dict]) -> m.CoursePlan:
    """All four values together, or None to clear them. Which values are right is the college's policy, not ours."""
    plan = _hold(db, plan_id, actor)
    if rule is not None:
        target, one, two, three = (rule[f] for f in RULE_FIELDS)
        if not SMALLEST_PERCENT <= target <= 100:
            raise PlanError(f"The target must be from {SMALLEST_PERCENT:g} to 100 percent. Nothing was changed.")
        if not SMALLEST_PERCENT <= one < two < three <= 100:
            raise PlanError(f"The cut-offs must rise from level 1 to level 3, and be from {SMALLEST_PERCENT:g} to 100 percent. Nothing was changed.")
    before = rule_of(plan)
    if rule != before:
        for f in RULE_FIELDS:
            setattr(plan, f, rule and rule[f])
        db.flush()
        _log(db, plan.id, actor, "rule_changed", {"from": before, "to": rule})
    return plan


# ---------- assessment weights and target levels ----------
def _by_id(weights: Dict[uuid.UUID, float]) -> Dict[str, float]:
    return {str(a): weights[a] for a in sorted(weights, key=str)}


def _stored_weights(db: Session, plan: m.CoursePlan) -> Dict[uuid.UUID, float]:
    """Also of assessments that are not in the plan at the moment."""
    return dict(db.execute(select(m.AssessmentWeight.assessment_id, m.AssessmentWeight.weight)
                           .where(m.AssessmentWeight.plan_id == plan.id)).tuples().all())


def set_weights(db: Session, plan_id, actor: Actor, weights: Dict[str, Optional[float]]) -> m.CoursePlan:
    """Of the assessments named, all covered by the plan; None removes one. The others stay as they are. Which weights are
    right is the college's policy, not ours: they count in proportion, so they need not add up to anything."""
    if any(w is not None and not SMALLEST_WEIGHT <= w <= LARGEST_WEIGHT for w in weights.values()):
        raise PlanError(f"A weight must be from {SMALLEST_WEIGHT:g} to {LARGEST_WEIGHT:g}. Nothing was changed.")
    new = {_id(assessment_id, "Assessment"): w for assessment_id, w in weights.items()}
    if len(new) != len(weights):
        raise PlanError("An assessment is named twice. Nothing was changed.")
    plan = _hold(db, plan_id, actor)
    if set(new) - set(db.scalars(covered(plan))):
        raise NotFound("Assessment not found")
    return _keep_weights(db, plan, actor, new)


def clear_weights(db: Session, plan_id, actor: Actor) -> m.CoursePlan:
    """All of them, also those of assessments that have left the plan: none comes back later unasked."""
    plan = _hold(db, plan_id, actor)
    return _keep_weights(db, plan, actor, dict.fromkeys(_stored_weights(db, plan)))


def _keep_weights(db: Session, plan: m.CoursePlan, actor: Actor, new: Dict[uuid.UUID, Optional[float]]) -> m.CoursePlan:
    rows = {x.assessment_id: x for x in db.scalars(select(m.AssessmentWeight).where(m.AssessmentWeight.plan_id == plan.id))}
    before = {a: x.weight for a, x in rows.items()}
    after = {a: w for a, w in {**before, **new}.items() if w is not None}
    if after == before:
        return plan
    for a, weight in new.items():
        if a not in rows and weight is not None:
            db.add(m.AssessmentWeight(plan_id=plan.id, assessment_id=a, weight=weight))
        elif a in rows and weight is None:
            db.delete(rows[a])
        elif a in rows:
            rows[a].weight = weight
    db.flush()
    _log(db, plan.id, actor, "weights_changed", {"from": _by_id(before), "to": _by_id(after)})
    return plan


def set_targets(db: Session, plan_id, actor: Actor, targets: Dict[str, Optional[float]]) -> m.CoursePlan:
    """The level COs, and POs and PSOs, should reach; None: no target, and then nothing is judged. Not the target mark of a
    student, which is in the rule."""
    if any(t is not None and not 0 < t <= MAX_LEVEL for t in targets.values()):
        raise PlanError(f"A target level must be above 0 and at most {MAX_LEVEL}. Nothing was changed.")
    plan = _hold(db, plan_id, actor)
    before = targets_of(plan)
    if targets != before:
        for f in TARGET_FIELDS:
            setattr(plan, f, targets[f])
        db.flush()
        _log(db, plan.id, actor, "targets_changed", {"from": before, "to": targets})
    return plan


# ---------- outcomes ----------
def _clean_code(value: str) -> str:
    code = value.strip()
    if not has_visible_text(code):
        raise PlanError("Enter a code, for example the one in your syllabus.")
    if len(code) > CODE_LIMIT or len(m.roll_key(code)) > 100:
        raise PlanError(f"A code has at most {CODE_LIMIT} characters.")
    if any(unicodedata.category(ch) in ("Cc", "Cs") for ch in code):
        raise PlanError("The code contains a character that cannot be stored.")
    return code


def _clean_description(value: str) -> str:
    text = value.strip()
    if not has_visible_text(text):
        raise PlanError("Enter a description.")
    if len(text) > DESCRIPTION_LIMIT:
        raise PlanError(f"A description has at most {DESCRIPTION_LIMIT} characters.")
    if any(unicodedata.category(ch) in ("Cc", "Cs") and ch not in "\n\r\t" for ch in text):
        raise PlanError("The description contains a character that cannot be stored.")
    return text


_CLEAN = {"code": _clean_code, "description": _clean_description}


def _refuse_code_in_use(db: Session, model, plan: m.CoursePlan, code: str, but=None) -> None:
    taken = db.scalar(select(model).where(model.plan_id == plan.id, model.code_key == m.roll_key(code)))
    if taken is not None and taken.id != but:
        raise PlanConflict(f"This plan already has {taken.code}. Nothing was changed.")


def _outcome(db: Session, model, plan: m.CoursePlan, outcome_id):
    row = db.scalar(select(model).where(model.id == _id(outcome_id, "Outcome"), model.plan_id == plan.id))
    if row is None:
        raise NotFound("Outcome not found")
    return row


def _add(db: Session, plan_id, actor: Actor, model, action: str, code: str, description: str, **kind) -> m.CoursePlan:
    code, description = _clean_code(code), _clean_description(description)
    plan = _hold(db, plan_id, actor)
    _refuse_code_in_use(db, model, plan, code)
    db.add(model(plan_id=plan.id, code=code, description=description, **kind))
    db.flush()
    _log(db, plan.id, actor, action, {**kind, "outcome": code, "description": description})
    return plan


def _change(db: Session, plan_id, actor: Actor, model, action: str, outcome_id, changes: Dict) -> m.CoursePlan:
    changes = {field: _CLEAN[field](value) if field in _CLEAN else value for field, value in changes.items()}
    plan = _hold(db, plan_id, actor)
    row = _outcome(db, model, plan, outcome_id)
    if "code" in changes:
        _refuse_code_in_use(db, model, plan, changes["code"], but=row.id)
    code = row.code
    changed = {f: {"from": getattr(row, f), "to": value} for f, value in changes.items() if getattr(row, f) != value}
    if changed:
        for field, change in changed.items():
            setattr(row, field, change["to"])
        db.flush()
        _log(db, plan.id, actor, action, {"outcome": code, "changes": changed})
    return plan


def add_outcome(db: Session, plan_id, actor: Actor, code: str, description: str) -> m.CoursePlan:
    return _add(db, plan_id, actor, m.CourseOutcome, "outcome_added", code, description)


def change_outcome(db: Session, plan_id, actor: Actor, outcome_id, changes: Dict) -> m.CoursePlan:
    return _change(db, plan_id, actor, m.CourseOutcome, "outcome_changed", outcome_id, changes)


def remove_outcome(db: Session, plan_id, actor: Actor, outcome_id) -> m.CoursePlan:
    """With its mappings; its questions are unmapped."""
    plan = _hold(db, plan_id, actor)
    row = _outcome(db, m.CourseOutcome, plan, outcome_id)
    mappings = db.execute(select(m.ProgrammeOutcome.code, m.OutcomeMapping.strength)
                          .join(m.OutcomeMapping, m.OutcomeMapping.programme_outcome_id == m.ProgrammeOutcome.id)
                          .where(m.OutcomeMapping.course_outcome_id == row.id)).all()
    _log(db, plan.id, actor, "outcome_removed", {"outcome": row.code, "description": row.description, "mappings": dict(map(tuple, mappings)),
                                                 "questions": _mapped_questions(db, m.QuestionOutcome.course_outcome_id == row.id)})
    db.delete(row)
    db.flush()
    return plan


def add_programme_outcome(db: Session, plan_id, actor: Actor, kind: str, code: str, description: str) -> m.CoursePlan:
    return _add(db, plan_id, actor, m.ProgrammeOutcome, "programme_outcome_added", code, description, kind=kind)


def change_programme_outcome(db: Session, plan_id, actor: Actor, outcome_id, changes: Dict) -> m.CoursePlan:
    return _change(db, plan_id, actor, m.ProgrammeOutcome, "programme_outcome_changed", outcome_id, changes)


def remove_programme_outcome(db: Session, plan_id, actor: Actor, outcome_id) -> m.CoursePlan:
    plan = _hold(db, plan_id, actor)
    row = _outcome(db, m.ProgrammeOutcome, plan, outcome_id)
    mappings = db.execute(select(m.CourseOutcome.code, m.OutcomeMapping.strength)
                          .join(m.OutcomeMapping, m.OutcomeMapping.course_outcome_id == m.CourseOutcome.id)
                          .where(m.OutcomeMapping.programme_outcome_id == row.id)).all()
    _log(db, plan.id, actor, "programme_outcome_removed",
         {"kind": row.kind, "outcome": row.code, "description": row.description, "mappings": dict(map(tuple, mappings))})
    db.delete(row)
    db.flush()
    return plan


# ---------- the matrix and the questions ----------
def set_mapping(db: Session, plan_id, actor: Actor, course_outcome_id, programme_outcome_id, strength: Optional[int]) -> m.CoursePlan:
    """One cell; None empties it. Both outcomes must be of this plan: the table itself cannot tell."""
    plan = _hold(db, plan_id, actor)
    co, po = _outcome(db, m.CourseOutcome, plan, course_outcome_id), _outcome(db, m.ProgrammeOutcome, plan, programme_outcome_id)
    row = db.scalar(select(m.OutcomeMapping).where(m.OutcomeMapping.course_outcome_id == co.id, m.OutcomeMapping.programme_outcome_id == po.id))
    before = row and row.strength
    if before == strength:
        return plan
    if row is None:
        db.add(m.OutcomeMapping(course_outcome_id=co.id, programme_outcome_id=po.id, strength=strength))
    elif strength is None:
        db.delete(row)
    else:
        row.strength = strength
    db.flush()
    _log(db, plan.id, actor, "mapping_changed", {"outcome": co.code, "programme_outcome": po.code, "from": before, "to": strength})
    return plan


def map_question(db: Session, plan_id, actor: Actor, question_id, course_outcome_id) -> m.CoursePlan:
    """The one CO this question assesses in this plan, or None. Published results do not lock it: it changes no mark."""
    plan = _hold(db, plan_id, actor)
    found = db.execute(select(m.SubQuestion, m.Question.assessment_id).join(m.Question, m.Question.id == m.SubQuestion.question_id)
                       .where(m.SubQuestion.id == _id(question_id, "Question"), m.Question.assessment_id.in_(covered(plan)))).first()
    if found is None:
        raise NotFound("Question not found")
    question, assessment_id = found
    outcome = None if course_outcome_id is None else _outcome(db, m.CourseOutcome, plan, course_outcome_id)
    row = db.scalar(select(m.QuestionOutcome).where(m.QuestionOutcome.subquestion_id == question.id, m.QuestionOutcome.plan_id == plan.id))
    before = None if row is None else db.get(m.CourseOutcome, row.course_outcome_id)
    if (before and before.id) == (outcome and outcome.id):
        return plan
    if row is None:
        db.add(m.QuestionOutcome(subquestion_id=question.id, plan_id=plan.id, course_outcome_id=outcome.id))
    elif outcome is None:
        db.delete(row)
    else:
        row.course_outcome_id = outcome.id
    db.flush()
    _log(db, plan.id, actor, "question_mapped", {"assessment_id": str(assessment_id), "question": question.full_id,
                                                "from": before and before.code, "to": outcome and outcome.code})
    return plan
