"""Regression tests: a faculty OCR correction must never race an evaluation that is already running.

The bug: an evaluation reads an answer's text, then spends seconds in the evaluator before it stores the
result. Nothing stopped faculty from correcting that answer in the meantime, so:
  * the run stored a DONE result computed from the OLD text, the correction's "re-evaluate me" marker
    landed on the plan the run then superseded, and the next (unforced) evaluation skipped the answer;
  * the submission left EVALUATING after the first answer was scored, so the frontend, the correction
    endpoint and a second /evaluate request all treated a still-running evaluation as finished;
  * a second /evaluate during a run scheduled a duplicate evaluation;
  * on SQLite a correction that arrived while the run was writing waited on the database lock and failed.

Interleavings are made deterministic by running the correction (or a second /evaluate) from inside the
evaluation at a chosen point: before the run writes anything for an answer, or just before it stores the
answer's scores. External services are fakes (see assessment_helpers.py)."""
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import orchestrator, submission_service as subs, text_evaluator
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.tests.assessment_helpers import fake_llm_factory
from backend.tests.test_assessment_workflow import F, env, run, setup_assessment, submit  # noqa: F401  (env is a fixture)

OLD_HINT = "The client sends SYN to the server"  # appears in the extracted (OCR) text of Q1(a)
CORRECTED = "Corrected by faculty: SYN, then SYN-ACK, then ACK opens the connection."


# ---------------------------------------------------------------- helpers
def _client():
    return TestClient(app, raise_server_exceptions=False)


def _confirmed_submission(c):
    """Extracted + OCR confirmed by faculty, not yet evaluated."""
    sid = submit(c, setup_assessment(c))
    assert run(c, sid, evaluate="false")["status"] == "NEEDS_REVIEW"
    assert c.post(f"/submissions/{sid}/confirm-ocr", headers=F).status_code == 200
    return sid


def _view(c, sid):
    return c.get(f"/submissions/{sid}", headers=F).json()


def _resp(c, sid, label):
    return next(r for r in _view(c, sid)["responses"] if r["subquestion"] == label)


def _subquestion_of(response_id) -> str:
    with new_session() as db:
        r = db.get(m.StudentResponse, response_id)
        return db.get(m.SubQuestion, r.subquestion_id).full_id


def _status(sid) -> str:
    with new_session() as db:
        return db.get(m.Submission, uuid.UUID(sid)).status


def _audit_actions(entity_id) -> list:
    with new_session() as db:
        return [a.action for a in db.query(m.AuditLog).filter_by(entity_id=str(entity_id))]


def _recording_llm(monkeypatch, *, fail_for=None):
    """Fake evaluator that records every prompt; raises GeminiUnavailableError (as a timeout does) for
    prompts containing `fail_for`."""
    prompts = []
    ok = fake_llm_factory()

    def llm(prompt):
        prompts.append(prompt)
        if fail_for and fail_for in prompt:
            raise GeminiUnavailableError("Gemini request timed out (DEADLINE_EXCEEDED).")
        return ok(prompt)

    monkeypatch.setattr(text_evaluator, "_default_llm", llm)
    return prompts


def _before_answer_is_planned(monkeypatch, label, action):
    """Run `action()` once, when the evaluation has read answer `label` but before it writes anything for it."""
    original, done = orchestrator.create_plan, []

    def hooked(db, resp, sq):
        if sq.full_id == label and not done:
            done.append(action())
        return original(db, resp, sq)

    monkeypatch.setattr(orchestrator, "create_plan", hooked)
    return done


def _before_scores_are_stored(monkeypatch, label, action):
    """Run `action()` once, after the evaluator returned for answer `label` and just before its scores are stored."""
    original, done = orchestrator._finalize, []

    def hooked(db, resp, sq, plan, evidence_items, hard_flags):
        if sq.full_id == label and not done:
            done.append(action())
        return original(db, resp, sq, plan, evidence_items, hard_flags)

    monkeypatch.setattr(orchestrator, "_finalize", hooked)
    return done


def _evaluate(sid, **kw):
    return subs.evaluate_submission(new_session, uuid.UUID(sid), **kw)


def _assert_scored_text_is_current(c, sid, prompts):
    """Every DONE answer must have been scored on the text it holds now."""
    for r in _view(c, sid)["responses"]:
        if r["plan"] and r["plan"]["status"] == "DONE":
            scored = [p for p in prompts if r["question_text"] in p]
            assert scored and r["student_text"] in scored[-1], f"{r['subquestion']} was scored on stale text"


# ---------------------------------------------------------------- 1. evaluation in progress
def test_submission_stays_evaluating_until_every_answer_is_done(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    seen = []
    _before_answer_is_planned(monkeypatch, "Q1b", lambda: seen.append(_status(sid)))

    _evaluate(sid)

    assert seen == ["EVALUATING"], "the run must hold EVALUATING until its last answer, not drop it after the first"
    assert _status(sid) == "NEEDS_REVIEW"  # released when the run ends


def test_second_evaluate_during_a_run_is_refused_and_not_scheduled(env, monkeypatch):
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    client = _client()
    replies = _before_answer_is_planned(
        monkeypatch, "Q1a", lambda: [client.post(f"/submissions/{sid}/evaluate", params=p, headers=F)
                                     for p in ({}, {"force": "true"}, {"sync": "true"})])

    _evaluate(sid)

    for r in replies[0]:
        assert r.status_code == 409, r.text
        assert "already" in r.json()["detail"].lower()
    assert len(prompts) == 4  # two readings per answer: no duplicate run


# ---------------------------------------------------------------- 2. correction during evaluation
def test_correction_while_its_answer_is_being_evaluated_is_refused_not_lost_or_overwritten(env, monkeypatch):
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    rid = _resp(env, sid, "Q1a")["id"]
    client = _client()
    replies = _before_answer_is_planned(
        monkeypatch, "Q1a", lambda: client.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F))

    _evaluate(sid)

    reply = replies[0]
    assert reply.status_code == 409, reply.text  # explicit refusal, never a silent loss
    detail = reply.json()["detail"].lower()
    assert "being evaluated" in detail and "not" in detail and "again" in detail  # says what happened and what to do
    q1a = _resp(env, sid, "Q1a")
    assert q1a["student_text"] != CORRECTED and q1a["plan"]["status"] == "DONE"
    assert "response.text_corrected" not in _audit_actions(rid)
    assert _view(env, sid)["ocr_review_confirmed"] is True
    _assert_scored_text_is_current(env, sid, prompts)


def test_correction_of_another_answer_mid_run_is_refused(env, monkeypatch):
    """Previously the run dropped EVALUATING after Q1(a), so a correction to Q1(b) slipped in and Q1(b) was
    then evaluated on text faculty had not confirmed."""
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    rid_b = _resp(env, sid, "Q1b")["id"]
    client = _client()
    replies = _before_answer_is_planned(
        monkeypatch, "Q1b", lambda: client.patch(f"/responses/{rid_b}/text", json={"text": CORRECTED}, headers=F))

    _evaluate(sid)

    assert replies[0].status_code == 409, replies[0].text
    assert not any(CORRECTED in p for p in prompts)  # unconfirmed text never reached the evaluator
    assert _view(env, sid)["ocr_review_confirmed"] is True


# ---------------------------------------------------------------- 3. evaluation completes while a correction arrives
def test_correction_arriving_while_the_run_stores_its_result_is_refused_immediately(env, monkeypatch):
    """Previously (SQLite dev DB) the correction blocked on the run's write lock and failed with a 500."""
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    rid = _resp(env, sid, "Q1b")["id"]
    client = _client()
    replies = _before_scores_are_stored(
        monkeypatch, "Q1b", lambda: client.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F))

    _evaluate(sid)

    assert replies[0].status_code == 409, replies[0].text
    assert _status(sid) == "NEEDS_REVIEW"
    _assert_scored_text_is_current(env, sid, prompts)
    # the moment the run has finished, the same correction is accepted and nothing overwrites it
    assert env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 200
    q1b = _resp(env, sid, "Q1b")
    assert q1b["student_text"] == CORRECTED and q1b["plan"]["status"] == "PENDING"


def test_stale_result_is_discarded_if_text_changes_without_the_status_guard(env, monkeypatch):
    """Defence in depth: even if the EVALUATING guard is bypassed (e.g. a restarted worker released a claim
    another worker still holds), a run never stores a result for text that changed under it."""
    sid = _confirmed_submission(env)
    prompts = _recording_llm(monkeypatch)
    rid = _resp(env, sid, "Q1a")["id"]

    def correct_behind_the_guard():
        with new_session() as db:  # bypass the API: release the claim, then correct as a racing writer would
            db.get(m.Submission, uuid.UUID(sid)).status = "NEEDS_REVIEW"
            db.flush()
            subs.correct_response_text(db, uuid.UUID(rid), CORRECTED, actor="Dr. Rao")
            db.get(m.Submission, uuid.UUID(sid)).status = "EVALUATING"
            db.commit()

    _before_answer_is_planned(monkeypatch, "Q1a", correct_behind_the_guard)

    outcome = _evaluate(sid)

    assert outcome["stale"] == 1 and outcome["evaluated"] == 1  # Q1(b) unaffected
    q1a = _resp(env, sid, "Q1a")
    assert q1a["student_text"] == CORRECTED  # the correction survived
    assert q1a["plan"] is None or q1a["plan"]["status"] != "DONE"  # nothing stored from the old text
    assert q1a["ai_marks"] is None  # no AI proposal for the corrected text, not 0
    assert "evaluation.discarded_stale" in _audit_actions(rid)
    _assert_scored_text_is_current(env, sid, prompts)


# ---------------------------------------------------------------- 4. evaluation fails / times out
def test_evaluator_timeout_releases_the_submission_and_correction_then_works(env, monkeypatch):
    sid = _confirmed_submission(env)
    q1a = _resp(env, sid, "Q1a")
    first = _recording_llm(monkeypatch, fail_for=q1a["question_text"])
    client = _client()
    replies = _before_scores_are_stored(
        monkeypatch, "Q1a", lambda: client.patch(f"/responses/{q1a['id']}/text", json={"text": CORRECTED}, headers=F))

    outcome = _evaluate(sid)

    # Q1(a) timed out after its bounded retries, so the run did not call the provider again for Q1(b)
    assert outcome["failed"] == 2 and outcome["evaluated"] == 0
    assert len(first) == 1
    assert replies[0].status_code == 409
    assert _status(sid) == "NEEDS_REVIEW"  # not stuck in EVALUATING
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "FAILED"
    q1b = _resp(env, sid, "Q1b")
    assert q1b["plan"]["status"] == "FAILED" and "Not attempted" in q1b["plan"]["tasks"][0]["error"]
    assert q1b["ai_marks"] is None

    # recoverable: correct, re-confirm, evaluate again
    # (the hook has already fired once; replace the failing evaluator with a healthy one)
    prompts = _recording_llm(monkeypatch)
    assert env.patch(f"/responses/{q1a['id']}/text", json={"text": CORRECTED}, headers=F).status_code == 200
    assert env.post(f"/submissions/{sid}/confirm-ocr", headers=F).status_code == 200
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 202
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "DONE" and _resp(env, sid, "Q1b")["plan"]["status"] == "DONE"
    assert len(prompts) == 4 and any(CORRECTED in p for p in prompts)  # both failed answers re-ran, nothing else


def test_unexpected_crash_mid_run_releases_the_submission(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)

    def boom(*a, **kw):
        raise RuntimeError("worker crashed")

    monkeypatch.setattr(orchestrator, "evaluate_response", boom)
    monkeypatch.setattr(subs.review_service, "recompute_submission_result",
                        _fail_once(subs.review_service.recompute_submission_result))
    with pytest.raises(RuntimeError):
        _evaluate(sid)
    assert _status(sid) != "EVALUATING"


def _fail_once(fn):
    state = {"failed": False}

    def wrapper(*a, **kw):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("database went away during the run")
        return fn(*a, **kw)
    return wrapper


def test_evaluation_interrupted_by_a_restart_is_released_at_startup(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    create_plan, release = orchestrator.create_plan, subs._release_evaluation

    class ProcessDied(BaseException):  # not an Exception: nothing in the run catches it, like a SIGKILL
        pass

    def die():
        raise ProcessDied()
    _before_answer_is_planned(monkeypatch, "Q1b", die)  # Q1(a) is committed, Q1(b) never finishes
    with pytest.raises(ProcessDied):
        with new_session() as db:  # a dying process runs no cleanup: claim directly, then run without release
            subs.claim_evaluation(db, uuid.UUID(sid))
            db.commit()
        monkeypatch.setattr(subs, "_release_evaluation", lambda *a: None)
        subs.run_claimed_evaluation(new_session, uuid.UUID(sid))
    assert _status(sid) == "EVALUATING"
    rid = _resp(env, sid, "Q1a")["id"]
    assert _client().patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 409
    assert _client().post(f"/submissions/{sid}/evaluate", headers=F).status_code == 409

    assert subs.release_interrupted_evaluations(new_session) == 1  # what startup does

    assert _status(sid) == "NEEDS_REVIEW"
    assert "submission.evaluation_interrupted" in _audit_actions(sid)
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "DONE"  # finished answers keep their results
    monkeypatch.setattr(orchestrator, "create_plan", create_plan)  # the restarted process is healthy
    monkeypatch.setattr(subs, "_release_evaluation", release)
    prompts = _recording_llm(monkeypatch)
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 202  # still confirmed
    assert len(prompts) == 2 and all("sliding window" in p.lower() for p in prompts)  # only the unfinished Q1(b) re-ran
    assert env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 200


def test_startup_recovery_failure_does_not_stop_the_app(env, monkeypatch, caplog):
    def broken(_factory):
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(subs, "release_interrupted_evaluations", broken)
    with caplog.at_level(logging.ERROR), TestClient(app) as c:  # runs the startup hook
        assert c.get("/health").status_code == 200
    assert "interrupted evaluations" in caplog.text


# ---------------------------------------------------------------- 5. normal correction after evaluation
def test_correction_after_evaluation_completes_is_saved_and_reevaluated(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    _evaluate(sid)
    rid = _resp(env, sid, "Q1a")["id"]

    assert env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 200
    view = _view(env, sid)
    assert view["status"] == "NEEDS_REVIEW" and view["ocr_review_confirmed"] is False
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "PENDING"

    prompts = _recording_llm(monkeypatch)
    assert env.post(f"/submissions/{sid}/confirm-ocr", headers=F).status_code == 200
    assert env.post(f"/submissions/{sid}/evaluate", headers=F).status_code == 202
    assert len(prompts) == 2 and all(CORRECTED in p for p in prompts)
    assert _resp(env, sid, "Q1a")["plan"]["status"] == "DONE"
    assert _status(sid) == "NEEDS_REVIEW"


# ---------------------------------------------------------------- 6. existing protections still hold
def test_evaluate_still_requires_confirmation_and_extraction(env):
    client = _client()
    sid = submit(env, setup_assessment(env))
    for p in ({}, {"sync": "true"}):
        r = client.post(f"/submissions/{sid}/evaluate", params=p, headers=F)
        assert r.status_code == 422 and "not been extracted" in r.json()["detail"]
    assert _status(sid) == "UPLOADED"

    run(env, sid, evaluate="false")  # extracted, not confirmed
    for p in ({}, {"force": "true"}, {"sync": "true"}):
        r = client.post(f"/submissions/{sid}/evaluate", params=p, headers=F)
        assert r.status_code == 422 and "confirm" in r.json()["detail"].lower()
    assert _status(sid) == "NEEDS_REVIEW"


def test_confirm_ocr_during_a_run_is_refused_with_an_accurate_reason(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    client = _client()
    replies = _before_answer_is_planned(monkeypatch, "Q1a", lambda: client.post(f"/submissions/{sid}/confirm-ocr", headers=F))
    _evaluate(sid)
    assert replies[0].status_code == 409 and "being evaluated" in replies[0].json()["detail"]


def test_reviewed_answer_keeps_its_review_through_a_correction_after_the_run(env, monkeypatch):
    sid = _confirmed_submission(env)
    _recording_llm(monkeypatch)
    _evaluate(sid)
    rid = _resp(env, sid, "Q1a")["id"]
    assert env.post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200

    assert env.patch(f"/responses/{rid}/text", json={"text": CORRECTED}, headers=F).status_code == 200
    q1a = _resp(env, sid, "Q1a")
    assert q1a["reviewed"] is True and len(q1a["reviews"]) == 1  # append-only review history untouched
