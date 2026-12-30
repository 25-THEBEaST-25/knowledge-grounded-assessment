"""The evaluation of one answer as a workflow graph: what its shape guarantees, which way each kind of answer takes, and
what it never does. What each step decides is tested where it was before (test_second_reading, test_ai_proposals, ...).

Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is that of test_assessment_access."""
import logging
import os
import re
import signal
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langsmith import utils
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import evaluation_graph, ocr_service, orchestrator, rag_service, submission_service, text_evaluator
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR, GOOD_SHEET, fake_llm_factory
from backend.tests.test_ai_proposals import correct_text, evaluate, marks_and_reviews
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_model_answers import answer, edit, sid
from backend.tests.test_second_reading import readings

START = ["load_answer", "check_material", "plan_evaluation"]
READ_TWICE = [*START, "retrieve_context", "first_reading", "second_reading", "validate_readings"]
END = ["record_outcome"]
LOOK = ["store_proposal", "assess_confidence", "flag_for_person", *END]


def edges():
    out = {}
    for e in orchestrator.GRAPH.get_graph().edges:
        out.setdefault(e.source, set()).add(e.target)
    return out


def ways(node="__start__", so_far=()):
    if node == "__end__":
        return [so_far]
    return [w for target in edges()[node] for w in ways(target, (*so_far, target) if target != "__end__" else so_far)]


def steps(w, full_id="Q1a"):
    return answer(w, full_id)["history"][0]["workflow"]["steps"]


def run_as(w, monkeypatch, llm, **params):
    monkeypatch.setattr(text_evaluator, "_default_llm", llm)
    r = evaluate(w, **{"force": "true", **params})
    assert r.status_code == 202, r.text
    return r.json()


# ---------- the shape ----------
def test_every_way_through_the_workflow_keeps_the_order_that_protects_the_marks():
    every = ways()
    assert len(every) > 5 and set(evaluation_graph.STEPS) == {s for w in every for s in w}
    for way in every:
        assert len(set(way)) == len(way)  # no step twice: a retry inside a run could award marks twice
        if way == ("load_answer",):
            continue
        assert way.index("store_proposal") < way.index("assess_confidence") and way[-1] == "record_outcome"
        assert ("flag_for_person" in way) != ("offer_as_candidate" in way)
        if "validate_readings" in way:  # two readings: none of them reaches the marks without the comparison
            assert "second_reading" in way
            assert way.index("validate_readings") < way.index("compare_readings") < way.index("store_proposal")
        if "second_reading" in way:
            assert "validate_reading" not in way


def test_a_step_that_is_missing_or_unknown_is_refused():
    with pytest.raises(ValueError, match="record_outcome"):
        evaluation_graph.build({name: lambda s, r: {} for name in evaluation_graph.STEPS[:-1]}, orchestrator.Run)


# ---------- the way of each kind of answer ----------
@pytest.mark.parametrize("statuses", [[{}], [{}, {"C2": "MISSING"}]])
def test_two_readings_are_validated_and_compared(world, monkeypatch, statuses):
    with new_session() as db:
        db.get(m.StudentResponse, uuid.UUID(answer(world)["id"])).ocr_confidence = 0.6
        db.commit()
    run_as(world, monkeypatch, readings(*statuses))
    assert steps(world) == [*READ_TWICE, "compare_readings", *LOOK]  # to a person's closer look, because of the 0.6


def test_an_answer_that_nothing_speaks_against_is_a_candidate_and_still_no_final_mark(world, monkeypatch):
    with new_session() as db:
        r = db.get(m.StudentResponse, uuid.UUID(answer(world)["id"]))
        r.ocr_confidence = r.mapping_confidence = 1.0
        r.needs_review, r.review_reasons = False, []
        db.commit()
    run_as(world, monkeypatch, fake_llm_factory())
    assert steps(world) == [*READ_TWICE, "compare_readings", "store_proposal", "assess_confidence", "offer_as_candidate", *END]
    r = answer(world)
    assert r["ai_marks"] == 4 and not r["needs_review"] and r["final_marks"] is None and not r["reviewed"] and r["reviews"] == []


def test_one_reading_needs_no_comparison(world, monkeypatch):
    monkeypatch.setenv("SECOND_READING_ENABLED", "false")
    run_as(world, monkeypatch, fake_llm_factory())
    assert steps(world) == [*START, "retrieve_context", "first_reading", "validate_reading", "store_proposal", *steps(world)[7:]]


@pytest.mark.parametrize("by_reading, asked, way", [
    ([GeminiUnavailableError("down")], 1, [*READ_TWICE[:5], *LOOK]),
    (["not json"], 1, [*READ_TWICE[:5], *LOOK]),
    ([{}, "not json"], 2, [*READ_TWICE[:6], *LOOK]),
])
def test_a_reading_that_fails_ends_the_reading_and_proposes_nothing(world, monkeypatch, by_reading, asked, way):
    calls = []
    run_as(world, monkeypatch, readings(*by_reading, calls=calls))
    assert steps(world) == way and answer(world)["ai_marks"] is None
    assert len([p for p in calls if "three-way handshake" in p]) == asked  # the second one is not paid for


def test_an_answer_that_is_not_there_is_never_sent_to_the_ai(world, monkeypatch):
    correct_text(world, " ")
    world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr")
    calls = []
    run_as(world, monkeypatch, fake_llm_factory(calls=calls))
    assert steps(world) == [*START, *LOOK] and answer(world)["ai_marks"] is None
    assert calls and not any("three-way handshake" in p for p in calls)


def test_an_answer_without_an_evaluator_goes_to_a_person(world, monkeypatch):
    correct_text(world, "def f(x):\n    return x")
    with new_session() as db:  # nothing in the question that would also need reading as text
        r = db.get(m.StudentResponse, uuid.UUID(answer(world)["id"]))
        assert orchestrator.classify_response(db.get(m.SubQuestion, r.subquestion_id).text, r.text)[0] == "CODE"
    world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr")
    run_as(world, monkeypatch, fake_llm_factory())
    assert steps(world) == [*START, *LOOK]
    r = answer(world)
    assert r["no_evaluator"] and r["ai_marks"] is None and "EVALUATOR_NOT_IMPLEMENTED" in r["review_reasons"]


@pytest.mark.parametrize("change, outcome", [(None, "ALREADY_EVALUATED"), ("Edited", "BLOCKED")])
def test_a_run_that_has_nothing_to_do_writes_nothing(world, change, outcome):
    if change:
        assert edit(world, text=change).status_code == 200
    before = marks_and_reviews()
    with new_session() as db:
        plans, logs = db.query(m.EvaluationPlan).count(), db.query(m.AuditLog).count()
        out = orchestrator.evaluate_response(db, uuid.UUID(answer(world)["id"]), llm=lambda _: pytest.fail("asked"))
        db.commit()
        assert out["status"] == outcome
        assert (db.query(m.EvaluationPlan).count(), db.query(m.AuditLog).count()) == (plans, logs)
    assert marks_and_reviews() == before


# ---------- what it never does ----------
def test_a_step_that_returns_something_else_stores_no_result_and_tells_the_log_no_answer(world, monkeypatch, caplog):
    before, history = marks_and_reviews(), len(answer(world)["history"])
    monkeypatch.setattr(orchestrator, "_compare_readings", lambda s, r: {"evidence": f"SECRET {s.answer_text}"})
    with caplog.at_level(logging.DEBUG):
        out = run_as(world, monkeypatch, fake_llm_factory())
    assert out["failed"] == 2 and len(answer(world)["history"]) == history
    after = marks_and_reviews()
    for table, plain, said, rows in (  # faculty are told on both answers of this sheet; no mark, evidence, review or text differs
            ("student_responses", "('needs_review', False), ('review_reasons', [])", "('needs_review', True), ('review_reasons', ['EVALUATION_CRASHED'])", 2),
            ("assessment_results", "('flags', [])", "('flags', ['EVALUATION_CRASHED'])", 1)):
        assert sum(said in row for row in after[table]) == rows
        after[table] = [row.replace(said, plain) for row in after[table]]
    assert after == before
    assert "ValidationError" in caplog.text or "validation error" in caplog.text
    assert "SECRET" not in caplog.text and answer(world)["student_text"][:20] not in caplog.text


def test_the_state_refuses_unknown_fields_and_hides_values():
    with pytest.raises(ValidationError) as exc:
        evaluation_graph.EvaluationState(final_marks="the student's words")
    assert "the student's words" not in str(exc.value)


def test_the_log_says_which_steps_ran_and_nothing_a_student_wrote(world, monkeypatch, caplog):
    with caplog.at_level(logging.INFO, logger=orchestrator.logger.name):
        run_as(world, monkeypatch, fake_llm_factory())
    line = next(x for x in caplog.messages if answer(world)["id"] in x)
    assert "outcome=DONE" in line and "first_reading>second_reading>validate_readings" in line and re.search(r"seconds=\d", line)
    assert answer(world)["student_text"][:15] not in caplog.text and answer(world)["question_text"][:15] not in caplog.text


def test_nothing_is_sent_to_langsmith_whatever_the_environment_says(world, monkeypatch):
    original, inside = orchestrator._compare_readings, []
    monkeypatch.setattr(orchestrator, "_compare_readings", lambda *a: (inside.append(utils.tracing_is_enabled()), original(*a))[1])
    utils.get_env_var.cache_clear()
    with monkeypatch.context() as traced:
        for name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2"):
            traced.setenv(name, "true")
        assert utils.tracing_is_enabled()  # so any other graph in this process would be traced
        run_as(world, monkeypatch, fake_llm_factory())
    utils.get_env_var.cache_clear()
    assert inside == [False, False]


def test_no_step_can_decide_or_publish():
    """The only writers of a person's decision are record_review and publish_result; the workflow knows neither."""
    for module in (orchestrator, evaluation_graph):
        source = Path(module.__file__).read_text()
        code = re.sub(r'""".*?"""|#[^\n]*', "", source, flags=re.S)
        assert not re.search(r"HumanReview|record_review|publish_result|\.published|final_marks|final_total", code), module.__name__


# ---------- interrupted and resumed ----------
def test_an_interrupted_evaluation_goes_on_with_the_answers_that_are_left(world, monkeypatch):
    """The server dies while the second answer is being read: the first one keeps its marks and is not paid for again."""
    for full_id in ("Q1a", "Q1b"):  # both must be read again
        correct_text(world, answer(world, full_id)["student_text"] + " Indeed.", full_id)
    submission = uuid.UUID(sid(world))
    with new_session() as db:
        submission_service.confirm_ocr_review(db, submission, "Alice")
        submission_service.claim_evaluation(db, submission)
        db.commit()
    calls = []

    class PowerCut(BaseException):
        pass

    def llm(prompt):
        calls.append(prompt)
        if len(calls) == 3:
            raise PowerCut
        return fake_llm_factory()(prompt)

    with monkeypatch.context() as dead, pytest.raises(PowerCut):
        dead.setattr(submission_service, "_release_evaluation", lambda *a: None)  # a dead process releases nothing
        submission_service.run_claimed_evaluation(new_session, submission, llm=llm)
    with new_session() as db:
        assert db.get(m.Submission, submission).status == "EVALUATING"
    assert submission_service.release_interrupted_evaluations(new_session) == 1  # what the next start does
    done = [q for q in ("Q1a", "Q1b") if answer(world, q)["ai_marks"] is not None]
    assert len(done) == 1

    again = []
    out = submission_service.evaluate_submission(new_session, submission, llm=fake_llm_factory(calls=again))
    assert (out["skipped"], out["evaluated"]) == (1, 1) and len(again) == 2  # two readings of the answer that was left
    assert [answer(world, q)["ai_marks"] for q in ("Q1a", "Q1b")] == [4, 2]
    with new_session() as db:
        for q in ("Q1a", "Q1b"):
            r = answer(world, q)
            assert db.query(m.CriterionScore).filter_by(response_id=uuid.UUID(r["id"])).count() == len(r["criteria"])


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_a_killed_process_leaves_no_half_written_answer_and_the_next_one_finishes(world, db_engine):
    """The same with a real process that gets SIGKILL in the middle of the second answer: no `finally` and no rollback of ours runs."""
    for full_id in ("Q1a", "Q1b"):
        correct_text(world, answer(world, full_id)["student_text"] + " Indeed.", full_id)
    submission, before = uuid.UUID(sid(world)), marks_and_reviews()
    with new_session() as db:
        submission_service.confirm_ocr_review(db, submission, "Alice")
        submission_service.claim_evaluation(db, submission)
        db.commit()
    calls = []

    def llm(prompt):
        calls.append(prompt)
        if len(calls) == 3:  # both readings of the first answer are done
            os.kill(os.getpid(), signal.SIGKILL)
        return fake_llm_factory()(prompt)

    db_engine.dispose()
    child = os.fork()
    if child == 0:
        try:
            submission_service.run_claimed_evaluation(new_session, submission, llm=llm)
        finally:
            os._exit(3)  # only if it was not killed
    _, status = os.waitpid(child, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL

    with new_session() as db:
        assert db.get(m.Submission, submission).status == "EVALUATING"
    left = [answer(world, q) for q in ("Q1a", "Q1b")]
    assert sorted(r["ai_marks"] is not None for r in left) == [False, True]  # one stored whole, nothing of the other
    with TestClient(app):  # the next start
        pass
    out = submission_service.evaluate_submission(new_session, submission, llm=fake_llm_factory())
    assert (out["skipped"], out["evaluated"], out["failed"]) == (1, 1, 0)
    assert [answer(world, q)["ai_marks"] for q in ("Q1a", "Q1b")] == [4, 2]
    assert marks_and_reviews()["human_reviews"] == before["human_reviews"]


# ---------- while something slow is awaited ----------
@pytest.fixture()
def others(db_engine):
    """Saves something over a connection of its own, without waiting. SQLite has one writer for the whole file: a transaction that
    has written keeps everybody else out until it ends, and after 5 seconds their requests fail."""
    impatient = {"connect_args": {"timeout": 0}} if db_engine.dialect.name == "sqlite" else {}
    engine = create_engine(db_engine.url, **impatient) if impatient else db_engine

    def save():
        with engine.begin() as c:
            c.execute(text("UPDATE sessions SET last_seen_at = last_seen_at"))
        return True

    yield save
    if engine is not db_engine:
        engine.dispose()


@pytest.mark.parametrize("fails", [False, True])
def test_others_can_save_while_the_ai_is_awaited(world, monkeypatch, others, fails):
    """Found by the first rehearsal with the default Gemini model, which takes its time: every other page answered with an error."""
    saved = []

    def llm(prompt):
        saved.append(others())
        if fails:
            raise GeminiUnavailableError("down")
        return fake_llm_factory()(prompt)

    search = rag_service.retrieve
    monkeypatch.setattr(rag_service, "retrieve", lambda *a, **k: saved.append(others()) or search(*a, **k))
    run_as(world, monkeypatch, llm)
    assert len(saved) == (3 if fails else 6)  # two answers: a search for each, and two readings or one that failed for both
    assert (answer(world)["ai_marks"] is None) == fails


def test_others_can_save_while_a_sheet_is_read(world, others):
    saved = []

    class SlowOCR(FakeOCR):
        def extract(self, image_bytes):
            saved.append(others())
            return super().extract(image_bytes)

    before = ocr_service.get_ocr_backend()
    ocr_service.set_ocr_backend(SlowOCR(GOOD_SHEET))
    ocr_service.clear_ocr_cache()
    try:
        assert world["alice"].post(f"/submissions/{sid(world)}/process", params={"sync": "true", "force": "true"}).status_code == 202
    finally:
        ocr_service.set_ocr_backend(before)
        ocr_service.clear_ocr_cache()
    assert saved and all(saved)
