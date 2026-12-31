"""Orchestrator: classifies the response, writes a persisted EvaluationPlan,
runs only the needed evaluators (the text evaluator reads twice), lets the consensus judge compare the
readings, then hands EVIDENCE to the deterministic Assessment Engine. It never assigns marks itself.

The order of these steps, and what is skipped when, is the workflow in evaluation_graph.py."""
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial, wraps
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import arithmetic, audit, choice_evaluator, consensus_judge, evaluation_graph, evaluation_service, personal_data, policy, rag_service, review_service, text_evaluator, visual_evaluator
from backend.app.services.assessment_engine import CriterionSpec, EvidenceItem, score_response
from backend.app.services.evaluation_graph import EvaluationState, Reading, ReadingFailure
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.app.services.prompt_data import tries_to_instruct
from backend.app.services.visible_text import has_visible_text

logger = logging.getLogger(__name__)

WORKING = ("MATH", "CODE")  # read by the text evaluator with rules of their own, if policy.working_evaluation_enabled()
FIXED_RULES = "fixed rules"  # in place of a model's name

_CODE_RE = re.compile(r"(\bdef \w+\(|\bint main\(|#include|\bpublic static|;\s*$|\{\s*$|\bfor \(|\bwhile \(|=>|\bimport \w+)", re.M)
_MCQ_RE = re.compile(r"(?m)^[^\S\n]*\(?[A-Da-d][\).]\s+\S.*\n\s*\(?[B-Eb-e][\).]\s+\S")
_VISUAL_RE = re.compile(r"\b(draw|sketch|diagram|figure|label the|plot|circuit|flowchart)\b", re.I)
_MATH_RE = re.compile(r"(\d\s*[=+\-*/^]\s*\d|\\frac|\bsolve\b|\bcalculate\b|\bcompute\b|\bderive\b|∫|∑|√)", re.I)


class StaleEvaluationError(RuntimeError):
    """The answer, its question or its model answer changed while it was being evaluated: the result must not be stored."""


def classify_response(question_text: str, answer_text: str) -> tuple[str, List[str]]:
    """Deterministic rules only (no LLM). Returns (type, reasons). Mixed => several signals."""
    sig: Dict[str, str] = {}
    if _MCQ_RE.search(question_text or ""):
        sig["MCQ"] = "question lists lettered options"
    if _CODE_RE.search(answer_text or ""):
        sig["CODE"] = "answer contains code-like syntax"
    if _VISUAL_RE.search(question_text or ""):
        sig["VISUAL"] = "question asks for a diagram/drawing"
    if len(_MATH_RE.findall(answer_text or "")) >= 2 or _MATH_RE.search(question_text or ""):
        sig["MATH"] = "numeric/mathematical working detected"
    if not sig:
        return "TEXT", ["no code/math/visual/MCQ signals; conceptual text answer"]
    if len(sig) == 1:
        return next(iter(sig)), list(sig.values())
    return "MIXED", [f"{k}: {v}" for k, v in sig.items()]


def _now():
    return datetime.now(timezone.utc)


def implemented() -> set:
    """The kinds of answer that have an AI evaluator. Drawings are added by _look_at_pictures, and a choice by choice_evaluator."""
    return {"TEXT", *(WORKING if policy.working_evaluation_enabled() else ())}


def _judge_choice(resp: m.StudentResponse, sq: m.SubQuestion) -> choice_evaluator.Verdict:
    criteria = [{"description": c.description} for c in sq.rubric.criteria] if sq.rubric else []
    return choice_evaluator.judge(sq.text, sq.model_answer.text if sq.model_answer else "", resp.text, criteria)


def create_plan(db: Session, resp: m.StudentResponse, sq: m.SubQuestion) -> m.EvaluationPlan:
    """The plan and its tasks, in the session but not yet written: the database hears of them after the AI has answered
    (evaluate_response). So the caller keeps autoflush off until then."""
    for old in db.query(m.EvaluationPlan).filter_by(response_id=resp.id, superseded=False):
        old.superseded = True
    verdict = _judge_choice(resp, sq)
    if verdict.is_choice:  # also if its question says "calculate" or "draw"
        return _plan_choice(db, resp, sq, verdict)
    rtype, reasons = classify_response(sq.text, resp.text)
    plan = m.EvaluationPlan(id=uuid.uuid4(), response_id=resp.id, response_type=rtype, status="PENDING")
    db.add(plan)
    needed, available = _kinds(rtype, reasons), implemented()
    if "TEXT" in needed:  # one reading of the whole text, with the rules for whatever it holds
        needed -= {kind for kind in WORKING if kind in available}
    for ev in sorted(needed):
        impl = ev in available
        plan.tasks.append(m.EvaluationTask(
            id=uuid.uuid4(), attempts=0, evaluator=ev, reason="; ".join(reasons) if impl else _why_a_person(ev, reasons, verdict),
            input_ref={"response_id": str(resp.id), "subquestion": sq.full_id, **review_service.fingerprints(sq)},
            status="PENDING" if impl else "NOT_IMPLEMENTED"))
    return plan


def _why_a_person(kind: str, reasons: List[str], verdict: choice_evaluator.Verdict) -> str:
    if kind == "MCQ":
        return f"This choice question requires faculty marking. {verdict.reason}"
    if kind in WORKING:
        return f"{kind} answers are not judged by the AI unless WORKING_EVALUATION_ENABLED is on; requires faculty marking. ({'; '.join(reasons)})"
    return f"{kind} evaluator is not implemented yet; requires faculty marking. ({'; '.join(reasons)})"


def _plan_choice(db: Session, resp: m.StudentResponse, sq: m.SubQuestion, verdict: choice_evaluator.Verdict) -> m.EvaluationPlan:
    unclear = verdict.right is None and has_visible_text(resp.text)  # without any text it is a missing answer, as elsewhere
    plan = m.EvaluationPlan(id=uuid.uuid4(), response_id=resp.id, response_type="MCQ", status="PENDING")
    db.add(plan)
    plan.tasks.append(m.EvaluationTask(
        id=uuid.uuid4(), attempts=0, evaluator="MCQ", reason=verdict.reason, status="NOT_IMPLEMENTED" if unclear else "PENDING",
        input_ref={"response_id": str(resp.id), "subquestion": sq.full_id, **review_service.fingerprints(sq),
                   **({"option_unclear": True} if unclear else {})}))
    return plan


def _kinds(rtype: str, reasons: List[str]) -> set:
    if rtype != "MIXED":
        return {rtype}
    return {"TEXT"} | {r.split(":")[0] for r in reasons if r.split(":")[0] in {"MATH", "CODE", "VISUAL", "MCQ"}}  # the conceptual part always


@dataclass(frozen=True)
class Run:
    """What the steps of one evaluation work with. Not part of the workflow's state, which holds plain values only."""
    db: Session
    resp: m.StudentResponse
    sq: m.SubQuestion
    sub: m.Submission
    llm: Optional[text_evaluator.LLM]
    actor: str
    work: "Work"


@dataclass
class Work:
    """Rows and inputs that one step makes for the next."""
    plan: Optional[m.EvaluationPlan] = None
    task: Optional[m.EvaluationTask] = None  # the one that reads the answer
    retrieval: Optional[rag_service.Retrieval] = None
    criteria: List[Dict] = field(default_factory=list)
    pictures: List[visual_evaluator.AnswerImage] = field(default_factory=list)  # not empty: the AI looks at them
    working: List[str] = field(default_factory=list)  # "MATH", "CODE": the AI reads them with rules of their own
    answer: personal_data.Cleaned = personal_data.Cleaned("")  # what the AI is given instead of the stored text
    read: Optional[Callable[[], tuple[text_evaluator.EvaluatorOutput, Dict]]] = None  # one call to the AI


def evaluate_response(db: Session, response_id, *, llm: Optional[text_evaluator.LLM] = None, force: bool = False,
                      actor: str = "system") -> Dict:
    """Plan + run + score one response, as the workflow in evaluation_graph.py. Idempotent unless force=True: a response
    whose current plan already finished is returned as-is (no re-run, no double marks), unless its question
    or model answer changed since. While the question waits for approval nothing is done, and an
    earlier proposal stays. Caller commits.

    Nothing is written before the AI has answered, which can take minutes: SQLite has one writer for the whole file, and would keep
    everybody else from saving, and from signing in, for as long."""
    resp = db.get(m.StudentResponse, response_id)
    run = Run(db, resp, db.get(m.SubQuestion, resp.subquestion_id), db.get(m.Submission, resp.submission_id), llm, actor, Work())
    started = time.monotonic()
    state = evaluation_graph.run(GRAPH, run, force=force)
    # Ids, steps and counts only: never the answer, the question or what the AI wrote.
    logger.info("evaluation response=%s plan=%s outcome=%s steps=%s flags=%s seconds=%.2f", resp.id, state.plan_id,
                state.outcome, ">".join(state.path), ",".join(sorted(set(state.flags))) or "-", time.monotonic() - started)
    if state.outcome == "ALREADY_EVALUATED":
        return {"status": state.outcome, "plan_id": state.plan_id}
    out = {"status": state.outcome, "plan_id": state.plan_id, "flags": state.flags}
    if state.outcome != "BLOCKED":
        failure = state.failure
        out["provider_error"] = failure.error if failure and failure.provider_unavailable else None
    return out


# ---------- the steps of the workflow, in order: (state, run) -> what changed ----------
def _load_answer(state: EvaluationState, run: Run) -> Dict:
    current = review_service.current_plan(run.db, run.resp.id)
    plan_id = str(current.id) if current else None
    if current and current.status == "DONE" and not state.force and not review_service.outdated_inputs(run.db, current, run.sq):
        return {"outcome": "ALREADY_EVALUATED", "plan_id": plan_id}
    if not run.sq.approved:  # changed after the run was claimed (submission_service.claim_evaluation)
        return {"outcome": "BLOCKED", "flags": ["WAITING_FOR_APPROVAL"], "plan_id": plan_id}
    return {"answer_text": run.resp.text, "judged_against": review_service.fingerprints(run.sq)}


def _check_material(_state: EvaluationState, run: Run) -> Dict:
    """Is there an answer, and an approved rubric and model answer to judge it against?"""
    rubric, ma = run.sq.rubric, run.sq.model_answer
    flags = []
    if not (rubric and rubric.approved and rubric.criteria):
        flags.append("RUBRIC_MISSING")
    if not (ma and ma.approved):
        flags.append("MODEL_ANSWER_NOT_APPROVED")
    elif not has_visible_text(ma.text):
        flags.append("MODEL_ANSWER_EMPTY")
    run.work.answer = _without_identifiers(run)
    run.work.pictures = _pictures(run)
    if not run.work.pictures and (not run.resp.detected or not run.resp.text.strip()):  # a drawing needs no text
        flags.append("ANSWER_NOT_FOUND")
    if not flags and run.work.answer.removed:  # the AI is given less than the person sees, and no picture
        return {"flags": ["IDENTIFIER_REMOVED"], "blocked": False}
    return {"flags": flags, "blocked": bool(flags)}


def _without_identifiers(run: Run) -> personal_data.Cleaned:
    """The answer without the student's name, roll number and the like. Only this leaves for the AI provider."""
    sq, student = run.sq, run.db.get(m.Student, run.sub.student_id)
    account = run.db.get(m.User, student.user_id) if student.user_id else None
    keep = [sq.text, sq.model_answer.text if sq.model_answer else ""]
    for c in sq.rubric.criteria if sq.rubric else []:
        keep += [c.description, *(c.expected_concepts or [])]
    return personal_data.without_identifiers(run.resp.text, name=student.name, roll_no=student.roll_no,
                                             account=(account.name, account.email) if account else (), keep="\n".join(map(str, keep)))


def _pictures(run: Run) -> List[visual_evaluator.AnswerImage]:
    """The pictures of this answer, if the question asks for a drawing and pictures may be sent to the AI provider. None if
    a name or number was read in the answer: it can be taken out of the text, but not out of a picture."""
    if run.work.answer.removed:
        return []
    if _judge_choice(run.resp, run.sq).is_choice:  # "Which diagram shows ..." with options: the letter is the answer
        return []
    if not policy.visual_evaluation_enabled() or "VISUAL" not in _kinds(*classify_response(run.sq.text, run.resp.text)):
        return []
    return visual_evaluator.answer_images(run.sub, run.resp)


def _look_at_pictures(plan: m.EvaluationPlan) -> None:
    """The visual evaluator sees the drawing and the text that was read, so it does the text evaluator's part as well."""
    for t in list(plan.tasks):
        if t.evaluator == "TEXT":
            plan.tasks.remove(t)
        elif t.evaluator == "VISUAL":
            t.status, t.reason = "PENDING", "question asks for a diagram/drawing; the AI looks at the pictures of this answer"


def _unwritten(step: Callable[[EvaluationState, Run], Dict]) -> Callable[[EvaluationState, Run], Dict]:
    """A step before the AI is asked: its queries do not write what is new in the session."""
    @wraps(step)
    def quietly(state: EvaluationState, run: Run) -> Dict:
        with run.db.no_autoflush:
            return step(state, run)
    return quietly


@_unwritten
def _plan_evaluation(state: EvaluationState, run: Run) -> Dict:
    plan = run.work.plan = create_plan(run.db, run.resp, run.sq)
    if run.work.pictures:
        _look_at_pictures(plan)
    audit.log(run.db, run.actor, "plan.created", "evaluation_plan", plan.id, {"type": plan.response_type})
    if state.blocked:  # nothing to mark, or nothing to mark it against: no evaluator runs and no marks are proposed
        for t in plan.tasks:
            if t.status == "PENDING":
                t.status, t.error = "FAILED", "Blocked: " + ", ".join(state.flags)
        return {"plan_id": str(plan.id)}
    plan.status = "RUNNING"
    task = run.work.task = next((t for t in plan.tasks if t.status == "PENDING"), None)
    by_rules = task is not None and task.evaluator == "MCQ"
    run.work.working = [] if task is None or by_rules or run.work.pictures else _working(run)
    return {"plan_id": str(plan.id), "has_evaluator": task is not None, "by_rules": by_rules,
            "read_twice": task is not None and not by_rules and policy.second_reading_enabled(),
            "flags": _reasons_from_the_plan(plan, run)}


def _working(run: Run) -> List[str]:
    if not policy.working_evaluation_enabled():
        return []
    kinds = _kinds(*classify_response(run.sq.text, run.resp.text))
    return [kind for kind in WORKING if kind in kinds]


def _reasons_from_the_plan(plan: m.EvaluationPlan, run: Run) -> List[str]:
    unclear = any((t.input_ref or {}).get("option_unclear") for t in plan.tasks)
    flags = ["OPTION_UNCLEAR"] if unclear else ["EVALUATOR_NOT_IMPLEMENTED"] if any(t.status == "NOT_IMPLEMENTED" for t in plan.tasks) else []
    if run.work.pictures:  # always a closer look: no text to check a claim against
        flags.append("JUDGED_FROM_PICTURE")
    if run.work.working:  # always a closer look: what OCR reads worst, by an evaluator nobody has measured
        flags.append("JUDGED_FROM_WORKING")
    sums = arithmetic.differing_sums(run.resp.text)
    if sums:
        flags.append("SUM_DIFFERS")
        for t in plan.tasks:
            t.input_ref = {**(t.input_ref or {}), "sums_that_differ": sums}
    return flags


def _compare_option(_state: EvaluationState, run: Run) -> Dict:
    """A choice question: fixed rules compare the option with the model answer's. Stored like a reading, so that the page and the
    audit show how the proposal came about."""
    task, verdict = run.work.task, _judge_choice(run.resp, run.sq)
    task.attempts, task.started_at = task.attempts + 1, _now()
    criterion = run.sq.rubric.criteria[0]
    out = text_evaluator.EvaluatorOutput(criteria=[text_evaluator.CriterionEvidenceOut(
        code=criterion.code, status="SATISFIED" if verdict.right else "INCORRECT", evidence=run.resp.text, rationale=verdict.reason, confidence=1.0)])
    given = {"question": run.sq.text, "model_answer": run.sq.model_answer.text, "answer": run.resp.text}
    evidence = _store_reading(run.db, task, run.resp, run.sq, [{"code": criterion.code, "description": criterion.description, "max_marks": criterion.max_marks}],
                              rag_service.Retrieval("NOT_ATTEMPTED", []), FIXED_RULES, out,
                              {"prompt_version": choice_evaluator.VERSION, "prompt_sha256": text_evaluator.sha256(json.dumps(given, sort_keys=True))}, None)
    task.status, task.finished_at = "DONE", _now()
    return {"evidence": evidence}


@_unwritten
def _retrieve_context(_state: EvaluationState, run: Run) -> Dict:
    """The approved notes that bear on the answer, and the approved rubric: everything both readings are given."""
    resp, sq, work = run.resp, run.sq, run.work
    work.task.status, work.task.attempts, work.task.started_at = "RUNNING", work.task.attempts + 1, _now()
    work.retrieval = rag_service.approved_only(run.db, sq, rag_service.retrieve(
        rag_service.get_rag(), str(run.sub.assessment_id), sq.full_id, f"{sq.text}\n{work.answer.text}"[:2000]))
    work.criteria = [{"code": c.code, "description": c.description, "max_marks": c.max_marks,
                      "expected_concepts": c.expected_concepts or [c.description]} for c in sq.rubric.criteria]
    if work.answer.removed:  # what was taken out, never the values
        work.task.input_ref = {**(work.task.input_ref or {}), "identifiers_removed": list(work.answer.removed)}
    given = {"question": sq.text, "model_answer": sq.model_answer.text, "criteria": work.criteria, "context": work.retrieval.chunks}
    llm = run.llm
    if work.pictures:
        seen = visual_evaluator.VisualInput(**given, images=work.pictures, ocr_text=work.answer.text)
        work.read = partial(visual_evaluator.evaluate, seen, llm and (lambda prompt, _pictures: llm(prompt)))
    else:
        work.read = partial(text_evaluator.evaluate, text_evaluator.EvalInput(
            **given, student_answer=work.answer.text, ocr_confidence=resp.ocr_confidence, working=work.working), llm)
    return {"flags": _instructions_to_the_ai(resp.text, sq.model_answer.text, work.retrieval.chunks)}


def _instructions_to_the_ai(answer: str, model_answer: str, chunks: List[Dict]) -> List[str]:
    """Reasons for a person to look, whatever the AI makes of it: also when a reading fails."""
    material = [model_answer, *(c["text"] for c in chunks)]
    return ((["ANSWER_IMITATES_PROMPT"] if tries_to_instruct(answer) else [])
            + (["MATERIAL_INSTRUCTS_AI"] if any(tries_to_instruct(t, material=True) for t in material) else []))


def _read(run: Run, number: int) -> Dict:
    """One separate call to the AI. It is given the same input as the other one and nothing of what that one said."""
    try:
        out, diagnostics = run.work.read()
    except (text_evaluator.EvaluatorOutputError, GeminiUnavailableError) as exc:
        provider = isinstance(exc, GeminiUnavailableError)
        task = run.work.task
        task.status, task.error, task.finished_at = "FAILED", str(exc)[:500], _now()
        if provider:
            task.input_ref = {**(task.input_ref or {}), "provider_unavailable": True}
        return {"failure": ReadingFailure(error=str(exc)[:500], provider_unavailable=provider), "flags": ["EVALUATOR_FAILED"]}
    return {"readings": [Reading(number=number, output=out, diagnostics=diagnostics)]}


def _first_reading(_state: EvaluationState, run: Run) -> Dict:
    return _read(run, 1)


def _second_reading(_state: EvaluationState, run: Run) -> Dict:
    return _read(run, 2)


def _validate_readings(state: EvaluationState, run: Run) -> Dict:
    """Keep each reading with where it came from. The evaluator has already refused unknown or missing criteria and invented
    sources; a quote that is not in the answer does not stop the reading, but a person must look."""
    task = run.work.task
    evidence = [_store_reading(run.db, task, run.resp, run.sq, run.work.criteria, run.work.retrieval, _model(run), r.output, r.diagnostics,
                               r.number if state.read_twice else None) for r in state.readings]
    task.status, task.finished_at, task.error = "DONE", _now(), None
    unverified = sorted({code for r in state.readings for code in r.diagnostics["unverified_quotes"]})
    if unverified:  # the evaluator cited words the student did not write
        task.input_ref = {**(task.input_ref or {}), "unverified_quotes": unverified}
    return {"evidence_by_reading": evidence, "evidence": [] if state.read_twice else evidence[0],
            "flags": (["QUOTE_NOT_IN_ANSWER"] if unverified else [])
            + (["CREDIT_WITHOUT_QUOTE"] if any(r.diagnostics["unquoted_credit"] for r in state.readings) else [])}


_validate_reading = _validate_readings  # the same for one reading, in the way that needs no comparison


def _compare_readings(state: EvaluationState, run: Run) -> Dict:
    differing = consensus_judge.differing_criteria(state.evidence_by_reading)
    run.work.task.input_ref = {**(run.work.task.input_ref or {}), "readings_differ": differing}
    if differing:
        return {"differing": differing, "flags": ["READINGS_DIFFER"]}
    return {"evidence": consensus_judge.agreed_evidence(state.evidence_by_reading)}


def _store_proposal(state: EvaluationState, run: Run) -> Dict:
    plan = run.work.plan
    plan.status = "FAILED" if state.blocked or state.failure else "DONE"
    _ensure_unchanged(run.db, run.resp, state.answer_text, run.sq, state.judged_against)
    total, max_total, flags = _finalize(run.db, run.resp, run.sq, plan, state.evidence, state.flags)
    return {"outcome": "BLOCKED" if state.blocked else plan.status, "ai_total": total, "max_total": max_total,
            "flags": [f for f in flags if f not in state.flags]}


def _assess_confidence(state: EvaluationState, run: Run) -> Dict:
    sure = [i.confidence for i in state.evidence]
    flags = sorted(set(state.flags)) + (["RESPONSE_FLAGGED_AT_EXTRACTION"] if run.resp.needs_review else [])
    return {"confidence": policy.assess_confidence(ocr=run.resp.ocr_confidence, mapping=run.resp.mapping_confidence,
                                                   evaluator=sum(sure) / len(sure) if sure else 0.0, hard_flags=flags)}


def _flag_for_person(state: EvaluationState, run: Run) -> Dict:
    run.resp.needs_review = True
    run.resp.review_reasons = state.confidence.reasons or [f"BAND_{state.confidence.band}"]
    return {}


def _offer_as_candidate(_state: EvaluationState, run: Run) -> Dict:
    """Nothing stands out. A person still decides the marks: this only says that nothing calls for a closer look."""
    run.resp.needs_review, run.resp.review_reasons = False, []
    return {}


def _record_outcome(state: EvaluationState, run: Run) -> Dict:
    db, resp, plan = run.db, run.resp, run.work.plan
    flags = sorted(set(state.flags))
    if plan.status == "FAILED":
        action, details = "response.evaluation_failed", {
            "ai_total": None, "max": state.max_total, "flags": flags,
            "errors": [t.error for t in plan.tasks if t.status == "FAILED" and t.error][:3]}
    elif state.differing:
        action, details = "response.readings_differ", {
            "ai_total": None, "max": state.max_total, "criteria": state.differing, "flags": flags}
    else:
        action, details = "response.scored", {"ai_total": state.ai_total, "max": state.max_total, "flags": flags,
                                              "confidence": state.confidence.overall, "band": state.confidence.band}
    audit.log(db, "system", action, "student_response", resp.id, details)
    steps = {"version": evaluation_graph.VERSION, "steps": [*state.path, "record_outcome"]}
    for t in plan.tasks:
        t.input_ref = {**(t.input_ref or {}), "workflow": steps}
    db.flush()
    review_service.recompute_submission_result(db, resp.submission_id)
    return {}


def _ensure_unchanged(db: Session, resp: m.StudentResponse, evaluated_text: str, sq: m.SubQuestion, judged_against: Dict) -> None:
    """Re-read the answer text, locking the row until commit (FOR UPDATE on PostgreSQL), so a correction
    can neither have landed while the evaluators ran nor land between this check and the commit. The question and
    its model answer are read again too; a change after that is found by review_service.outdated_inputs."""
    db.refresh(resp, attribute_names=["text"], with_for_update=True)
    if resp.text != evaluated_text:
        raise StaleEvaluationError("the answer text was corrected while it was being evaluated")
    db.refresh(sq, attribute_names=["text", "approved", "model_answer"])
    if sq.model_answer is not None:
        db.refresh(sq.model_answer, attribute_names=["text"])
    if not sq.approved or review_service.fingerprints(sq) != judged_against:
        raise StaleEvaluationError("the question or its model answer was changed while the answer was being evaluated")


def _model(run: Run) -> str:
    return evaluation_service.get_model_name() if run.llm is None else "injected-test-llm"


def _store_reading(db, task: m.EvaluationTask, resp, sq, criteria, retrieval, model: str, out, diag, number: Optional[int]) -> List[EvidenceItem]:
    """One reading with its provenance and evidence. `number` is 1 or 2, or None when the answer is read once."""
    provenance = {  # enough to tell whether two evaluations had the same inputs and the same prompt
        "model": model, "prompt_version": diag["prompt_version"], "prompt_sha256": diag["prompt_sha256"],
        "answer_sha256": text_evaluator.sha256(resp.text), **review_service.fingerprints(sq),
        "rubric": [{k: c[k] for k in ("code", "description", "max_marks")} for c in criteria],
        "retrieval": {"status": retrieval.status, "refs": [c["ref"] for c in retrieval.chunks]},
        "ocr_confidence": resp.ocr_confidence, "evaluated_at": _now().isoformat(),
    }
    db.flush()  # the plan and its tasks, which were not written while the AI was awaited
    result = m.EvaluationResult(task_id=task.id, response_id=resp.id,
                                raw_output=out.model_dump() | diag | {"provenance": provenance} | ({"reading": number} if number else {}),
                                model=model[:100], retrieval_status=retrieval.status,
                                retrieved_chunks=[{k: c[k] for k in ("ref", "point_id", "source", "doc_type", "scope", "document_id", "score")}
                                                  for c in retrieval.chunks])
    db.add(result)
    db.flush()
    by_code = {c.code: c for c in sq.rubric.criteria}
    items: List[EvidenceItem] = []
    for ce in out.criteria:
        ev = m.Evidence(result_id=result.id, criterion_id=by_code[ce.code].id, status=ce.status,
                        evidence_text=ce.evidence, confidence=ce.confidence, source_refs=ce.source_refs,
                        region_ref=resp.region_ref or {})
        db.add(ev)
        db.flush()
        items.append(EvidenceItem(ce.code, ce.status, ce.confidence, str(ev.id)))
    return items


def _finalize(db, resp, sq, plan, evidence_items, hard_flags: List[str]) -> tuple[float, float, List[str]]:
    """Deterministic scoring + persistence, replacing (never adding to) earlier awards. Returns the total, the maximum and
    all flags."""
    criteria = [CriterionSpec(str(c.id), c.code, c.max_marks, c.partial_credit)
                for c in (sq.rubric.criteria if sq.rubric and sq.rubric.approved else [])]
    res = score_response(criteria, evidence_items, sq.max_marks)
    db.query(m.CriterionScore).filter_by(response_id=resp.id).delete()
    failed = plan.status == "FAILED"  # no evidence to score: store no marks at all, never a row of zeros
    differing = review_service.recorded_differences(plan)  # two readings, no judgement: no marks either
    for a in ([] if failed or differing else res.awards):
        db.add(m.CriterionScore(response_id=resp.id, criterion_id=uuid.UUID(a.criterion_id),
                                evidence_id=uuid.UUID(a.evidence_id) if a.evidence_id else None,
                                awarded=a.awarded, max_marks=a.max_marks, confidence=a.confidence, flags=a.flags))
    # Differing readings did give evidence; it is not scored, which is not the same as missing.
    return res.total, res.max_total, sorted(set(hard_flags) | set(res.flags) - ({"MISSING_EVIDENCE"} if differing else set()))


GRAPH = evaluation_graph.build({  # looked up when they run, so a test can put another function in a step's place
    name: (lambda state, run, step=f"_{name}": globals()[step](state, run)) for name in evaluation_graph.STEPS}, Run)
