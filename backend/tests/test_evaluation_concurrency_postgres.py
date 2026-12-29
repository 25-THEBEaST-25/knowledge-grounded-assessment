"""PostgreSQL-only: the evaluation, processing, correction, confirmation and review guards under real row locks
and concurrent transactions.

SQLite (the rest of the suite) serialises every writer, so it cannot show the production interleavings:
under PostgreSQL READ COMMITTED a plain status check passes while the other transaction is still
uncommitted, and the race is decided by the row lock and the re-checked WHERE clause.

Runs only when SNAPTIX_TEST_POSTGRES_URL is set (CI sets it). Each run creates and drops its own
schema, so it never touches existing tables -- still, point it at a scratch database only."""
import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy import create_engine, text, update
from sqlalchemy.exc import OperationalError

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.app.main import app
from backend.app.services import (ocr_service, orchestrator, rag_service, review_service, submission_service as subs,
                                  text_evaluator)
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR, HashEmbedder, fake_llm_factory
from backend.tests.auth_helpers import sign_in
from backend.tests.test_assessment_workflow import F, run, setup_assessment, submit

PG_URL = os.getenv("SNAPTIX_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="set SNAPTIX_TEST_POSTGRES_URL to a scratch PostgreSQL database")

CORRECTED = "Corrected by faculty: SYN, then SYN-ACK, then ACK opens the connection."
BLOCKED = 0.5  # seconds a thread must stay blocked to count as waiting on a row lock


@pytest.fixture()
def pg(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(PG_URL)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}"})
    set_engine(engine)
    m.Base.metadata.create_all(engine)
    F.clear()
    F.update(sign_in("faculty", name="Dr. Rao"))
    rag_service.set_rag(rag_service.RAG(client=QdrantClient(":memory:"), embedder=HashEmbedder(), collection="t"))
    ocr_service.set_ocr_backend(FakeOCR(GOOD_SHEET))
    ocr_service.clear_ocr_cache()
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory())
    try:
        yield TestClient(app)
    finally:
        rag_service.set_rag(None)
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _confirmed(c):
    sid = submit(c, setup_assessment(c))
    run(c, sid, evaluate="false")
    assert c.post(f"/submissions/{sid}/confirm-ocr", headers=F).status_code == 200
    q1a = next(r for r in c.get(f"/submissions/{sid}", headers=F).json()["responses"] if r["subquestion"] == "Q1a")
    return uuid.UUID(sid), uuid.UUID(q1a["id"])


def _in_thread(fn):
    out = {}

    def target():
        try:
            out["value"] = fn()
        except Exception as exc:  # noqa: BLE001 -- surfaced to the test
            out["error"] = exc
    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, out


def _text(rid):
    with new_session() as db:
        return db.get(m.StudentResponse, rid).text


def test_correction_racing_an_uncommitted_claim_waits_then_is_refused(pg):
    """The correction's status read passes (the claim is not committed yet); its compare-and-set then waits
    on the row lock and, once the claim commits, matches nothing. A plain status check would have let it in."""
    sid, rid = _confirmed(pg)
    claimer = new_session()
    subs.claim_evaluation(claimer, sid)  # UPDATE executed, transaction still open

    def correct():
        with new_session() as db:
            subs.correct_response_text(db, rid, CORRECTED, actor="Dr. Rao")
            db.commit()
    t, out = _in_thread(correct)
    t.join(BLOCKED)
    assert t.is_alive(), "the correction must wait for the claim's row lock"
    claimer.commit()
    claimer.close()
    t.join(10)

    assert isinstance(out.get("error"), subs.EvaluationInProgressError), out
    assert _text(rid) != CORRECTED


def test_claim_racing_an_uncommitted_correction_waits_then_is_refused(pg):
    sid, rid = _confirmed(pg)
    corrector = new_session()
    subs.correct_response_text(corrector, rid, CORRECTED, actor="Dr. Rao")
    corrector.flush()

    def claim():
        with new_session() as db:
            subs.claim_evaluation(db, sid)
            db.commit()
    t, out = _in_thread(claim)
    t.join(BLOCKED)
    assert t.is_alive(), "the claim must wait for the correction's row lock"
    corrector.commit()
    corrector.close()
    t.join(10)

    err = out.get("error")
    assert isinstance(err, subs.SubmissionError) and "confirm" in str(err).lower(), out
    with new_session() as db:
        assert db.get(m.Submission, sid).status == "NEEDS_REVIEW"
    assert _text(rid) == CORRECTED


def test_two_concurrent_claims_exactly_one_wins(pg):
    sid, _ = _confirmed(pg)
    first = new_session()
    subs.claim_evaluation(first, sid)

    def claim():
        with new_session() as db:
            subs.claim_evaluation(db, sid)
            db.commit()
    t, out = _in_thread(claim)
    t.join(BLOCKED)
    assert t.is_alive()
    first.commit()
    first.close()
    t.join(10)
    assert isinstance(out.get("error"), subs.EvaluationInProgressError), out


def test_text_changed_during_the_evaluator_call_is_never_stored(pg, monkeypatch):
    """On PostgreSQL nothing blocks a writer during the evaluator call (the run's open transaction holds
    no lock on the answer row), so this is where a stale result used to be stored."""
    sid, rid = _confirmed(pg)
    ok, fired = fake_llm_factory(), []

    def llm(prompt):
        if not fired:  # a writer that bypassed the EVALUATING guard commits while the evaluator runs
            fired.append(True)
            with new_session() as db:
                db.execute(update(m.StudentResponse).where(m.StudentResponse.id == rid).values(text=CORRECTED))
                db.commit()
        return ok(prompt)
    monkeypatch.setattr(text_evaluator, "_default_llm", llm)

    outcome = subs.evaluate_submission(new_session, sid)

    assert outcome["stale"] == 1 and outcome["evaluated"] == 1
    with new_session() as db:
        assert db.query(m.CriterionScore).filter_by(response_id=rid).count() == 0
        assert db.get(m.Submission, sid).status == "NEEDS_REVIEW"


def test_answer_row_stays_locked_from_the_text_check_until_the_result_commits(pg, monkeypatch):
    sid, rid = _confirmed(pg)
    original, seen = orchestrator._finalize, {}

    def hooked(db, resp, sq, plan, evidence_items, hard_flags):
        if resp.id == rid and "thread" not in seen:
            def write():
                with new_session() as other:
                    other.execute(update(m.StudentResponse).where(m.StudentResponse.id == rid).values(text=CORRECTED))
                    other.commit()
            t, _ = _in_thread(write)
            t.join(BLOCKED)
            seen["thread"], seen["blocked"] = t, t.is_alive()
        return original(db, resp, sq, plan, evidence_items, hard_flags)
    monkeypatch.setattr(orchestrator, "_finalize", hooked)

    subs.evaluate_submission(new_session, sid)
    seen["thread"].join(10)

    assert seen["blocked"], "a write to the answer must wait until the checked result is committed"


# ---------------------------------------------------------------- processing (claim_processing) under row locks
def _evaluated(c):
    """Processed, confirmed and evaluated; nothing reviewed yet."""
    sid = submit(c, setup_assessment(c))
    run(c, sid)
    q1a = next(r for r in c.get(f"/submissions/{sid}", headers=F).json()["responses"] if r["subquestion"] == "Q1a")
    return uuid.UUID(sid), uuid.UUID(q1a["id"])


def _race(first_op, second_op):
    """Run first_op in an open transaction, start second_op in another thread, check it blocks on the row lock,
    commit the first, and return the second's outcome."""
    def second():
        with new_session() as db:
            out = second_op(db)
            db.commit()
            return out

    first = new_session()
    try:  # always end the first transaction, so a failed check cannot leave the schema locked at teardown
        first_op(first)
        t, out = _in_thread(second)
        t.join(BLOCKED)
        blocked = t.is_alive()
        first.commit()
    finally:
        first.close()
    t.join(10)
    assert blocked, "the second operation must wait for the first one's row lock"
    assert not t.is_alive()
    return out


def _sub_state(sid):
    with new_session() as db:
        s = db.get(m.Submission, sid)
        return s.status, s.ocr_review_confirmed


def test_force_process_racing_an_uncommitted_evaluation_claim_waits_then_is_refused(pg):
    """The process request reads NEEDS_REVIEW (the claim is not committed yet), so a status check alone would let
    the reprocess through; its compare-and-set waits on the row lock and then matches nothing."""
    sid, _ = _confirmed(pg)
    out = _race(lambda db: subs.claim_evaluation(db, sid),
                lambda db: subs.claim_processing(db, sid, force=True))
    assert isinstance(out.get("error"), subs.EvaluationInProgressError), out
    assert _sub_state(sid) == ("EVALUATING", True)


def test_evaluation_claim_racing_an_uncommitted_process_claim_waits_then_is_refused(pg):
    sid, _ = _confirmed(pg)
    out = _race(lambda db: subs.claim_processing(db, sid, force=True),
                lambda db: subs.claim_evaluation(db, sid))
    assert isinstance(out.get("error"), subs.ProcessingInProgressError), out
    assert _sub_state(sid) == ("PROCESSING", False)


def test_two_concurrent_process_claims_exactly_one_wins(pg):
    sid, _ = _confirmed(pg)
    out = _race(lambda db: subs.claim_processing(db, sid, force=True),
                lambda db: subs.claim_processing(db, sid, force=True))
    assert isinstance(out.get("error"), subs.ProcessingInProgressError), out


def test_process_claim_racing_an_uncommitted_review_waits_then_sees_it(pg):
    sid, rid = _evaluated(pg)
    out = _race(lambda db: review_service.record_review(db, rid, reviewer="Dr. Rao", action="ACCEPT", final_marks=None),
                lambda db: subs.claim_processing(db, sid, force=True))
    assert isinstance(out.get("error"), subs.ReviewedSubmissionError), out
    with new_session() as db:
        assert db.query(m.HumanReview).filter_by(response_id=rid).count() == 1  # the review survived
        assert db.get(m.Submission, sid).status == "NEEDS_REVIEW"


def test_review_racing_an_uncommitted_process_claim_waits_then_is_refused(pg):
    sid, rid = _evaluated(pg)
    out = _race(lambda db: subs.claim_processing(db, sid, force=True),
                lambda db: review_service.record_review(db, rid, reviewer="Dr. Rao", action="ACCEPT", final_marks=None))
    assert isinstance(out.get("error"), review_service.ReviewConflictError), out
    with new_session() as db:
        assert db.query(m.HumanReview).filter_by(response_id=rid).count() == 0


@pytest.mark.parametrize("statuses, new_marks", [({"C2": "MISSING"}, 2), ({}, 4)], ids=["other marks", "the same marks"])
def test_accept_racing_an_uncommitted_evaluation_waits_then_accepts_only_the_marks_it_was_sent_for(pg, statuses, new_marks):
    """A running evaluation holds the answer, not the submission (its claim is committed already): with the submission row
    alone the review would still read the earlier 4 marks, and save them after the evaluation had replaced them by 2."""
    sid, rid = _evaluated(pg)
    with new_session() as db:
        subs.claim_evaluation(db, sid)
        db.commit()
    out = _race(lambda db: orchestrator.evaluate_response(db, rid, llm=fake_llm_factory(statuses), force=True),
                lambda db: review_service.record_review(db, rid, reviewer="Dr. Rao", action="ACCEPT", final_marks=None))
    with new_session() as db:
        assert review_service.response_marks(db, db.get(m.StudentResponse, rid))["ai_marks"] == new_marks
        accepted = [(h.ai_marks, h.final_marks) for h in db.query(m.HumanReview).filter_by(response_id=rid)]
    if new_marks == 4:
        assert "error" not in out and accepted == [(4, 4)], out
    else:
        assert isinstance(out.get("error"), review_service.ReviewConflictError) and "evaluated again" in str(out["error"]), out
        assert accepted == []


@pytest.mark.parametrize("action, marks", [("MODIFY", 3), ("ACCEPT", None)])
def test_a_review_does_not_wait_for_the_ai_provider(pg, action, marks):
    """The evaluation refers to the answer from its first insert on, for as long as the provider takes. A review must wait
    only for the short step at the end that stores the new marks, not for the provider."""
    sid, rid = _evaluated(pg)
    with new_session() as db:
        subs.claim_evaluation(db, sid)
        db.commit()
    asked, answer_now = threading.Event(), threading.Event()

    def slow_llm(prompt):
        asked.set()
        assert answer_now.wait(20)
        return fake_llm_factory({"C2": "MISSING"})(prompt)

    def evaluate():
        with new_session() as db:
            orchestrator.evaluate_response(db, rid, llm=slow_llm, force=True)
            db.commit()

    def review():
        with new_session() as db:
            review_service.record_review(db, rid, reviewer="Dr. Rao", action=action, final_marks=marks, comment="Checked")
            db.commit()

    running, evaluated = _in_thread(evaluate)
    assert asked.wait(10)
    try:
        t, out = _in_thread(review)
        t.join(5)
        waited = t.is_alive()
    finally:
        answer_now.set()
        running.join(20)
        t.join(20)
    assert not waited, "the review waited for the AI provider"
    assert "error" not in out and "error" not in evaluated, (out, evaluated)
    with new_session() as db:  # decided first, evaluated afterwards: the person's marks stand, the new proposal is shown beside them
        now = review_service.response_marks(db, db.get(m.StudentResponse, rid))
        assert (now["final_marks"], now["ai_marks"]) == (marks or 4, 2)


def test_confirmation_racing_an_uncommitted_process_claim_waits_then_is_refused(pg):
    sid = uuid.UUID(submit(pg, setup_assessment(pg)))
    run(pg, str(sid), evaluate="false")
    out = _race(lambda db: subs.claim_processing(db, sid, force=True),
                lambda db: subs.confirm_ocr_review(db, sid, actor="Dr. Rao"))
    assert isinstance(out.get("error"), subs.ProcessingInProgressError), out
    assert _sub_state(sid) == ("PROCESSING", False)  # never confirmed for text nobody has seen


def test_correction_racing_an_uncommitted_process_claim_waits_then_is_refused(pg):
    sid, rid = _confirmed(pg)
    out = _race(lambda db: subs.claim_processing(db, sid, force=True),
                lambda db: subs.correct_response_text(db, rid, CORRECTED, actor="Dr. Rao"))
    assert isinstance(out.get("error"), subs.ProcessingInProgressError), out
    assert _text(rid) != CORRECTED


# ---------------------------------------------------------------- stored answers and approvals (test_lost_answers.py)
def _claimed(c, *, force):
    """A sheet whose Q1a was corrected by faculty, claimed (committed) for another reading."""
    sid = uuid.UUID(submit(c, setup_assessment(c)))
    run(c, str(sid), evaluate="false")
    with new_session() as db:
        q1a = (db.query(m.StudentResponse).join(m.SubQuestion).filter(m.StudentResponse.submission_id == sid,
                                                                     m.SubQuestion.full_id == "Q1a").one())
        subs.correct_response_text(db, q1a.id, CORRECTED, actor="Dr. Rao")
        db.commit()
    if force:
        with new_session() as db:
            assert subs.claim_reading(db, sid, force=True) == subs.REPLACE
            db.commit()
    return sid


def _answers(sid):
    with new_session() as db:
        return {full_id: text_ for full_id, text_ in db.query(m.SubQuestion.full_id, m.StudentResponse.text)
                .join(m.StudentResponse, m.StudentResponse.subquestion_id == m.SubQuestion.id)
                .filter(m.StudentResponse.submission_id == sid)}


def _withdraw_approval(db, sid):
    """What editing Q1a does (materials_service.edit_subquestion and its route)."""
    a = db.get(m.Assessment, db.get(m.Submission, sid).assessment_id)
    q = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == a.id, m.SubQuestion.full_id == "Q1a").one()
    q.approved, a.status = False, "DRAFT"
    db.flush()


def _approve_new_question(db, sid):
    a = db.get(m.Assessment, db.get(m.Submission, sid).assessment_id)
    q = db.query(m.Question).filter_by(assessment_id=a.id).first()
    db.add(m.SubQuestion(question_id=q.id, key="c", full_id="Q1c", text="New?", max_marks=1, approved=True))
    db.execute(update(m.Assessment).where(m.Assessment.id == a.id).values(status="MATERIALS_APPROVED"))
    db.flush()


def _store(db, sid):
    return subs.run_claimed_processing(db, sid, mode=subs.REPLACE)


def test_storing_answers_waits_for_an_uncommitted_edit_then_stores_nothing(pg):
    sid = _claimed(pg, force=True)
    before = _answers(sid)
    out = _race(lambda db: _withdraw_approval(db, sid), lambda db: _store(db, sid))
    assert out["value"]["status"] == "FAILED" and "approv" in out["value"]["error"], out
    assert _answers(sid) == before and _sub_state(sid)[0] == "FAILED"


def test_an_edit_waits_for_answers_being_stored_and_loses_none(pg):
    sid = _claimed(pg, force=True)
    out = _race(lambda db: _store(db, sid), lambda db: _withdraw_approval(db, sid))
    assert "error" not in out, out
    assert _answers(sid)["Q1a"] == CORRECTED and set(_answers(sid)) == {"Q1a", "Q1b"}


def test_two_runs_of_one_claim_store_the_answers_once(pg):
    sid = _claimed(pg, force=True)
    out = _race(lambda db: _store(db, sid), lambda db: _store(db, sid))
    assert isinstance(out.get("error"), subs.SubmissionBusyError), out
    assert _answers(sid)["Q1a"] == CORRECTED and set(_answers(sid)) == {"Q1a", "Q1b"}
    assert _sub_state(sid)[0] == "NEEDS_REVIEW"


def test_two_requests_for_a_missing_answer_exactly_one_reads_the_sheet(pg):
    sid = _claimed(pg, force=False)
    with new_session() as db:
        _approve_new_question(db, sid)
        db.commit()
    out = _race(lambda db: subs.claim_reading(db, sid), lambda db: subs.claim_reading(db, sid))
    assert isinstance(out.get("error"), subs.ProcessingInProgressError), out


def test_publishing_waits_for_an_uncommitted_approval_then_names_the_missing_answer(pg):
    sid, _ = _evaluated(pg)
    for r in pg.get(f"/submissions/{sid}", headers=F).json()["responses"]:
        assert pg.post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}, headers=F).status_code == 200
    out = _race(lambda db: _approve_new_question(db, sid),
                lambda db: review_service.publish_result(db, sid, reviewer="Dr. Rao"))
    assert isinstance(out.get("error"), review_service.ReviewConflictError) and "Q1c" in str(out["error"]), out


@pytest.mark.parametrize("moment", ["while reading", "after writing"])
def test_a_lost_database_connection_keeps_every_earlier_answer(pg, monkeypatch, moment):
    sid = _claimed(pg, force=True)
    before = _answers(sid)
    ocr = FakeOCR("Q1(a) Another reading.\nQ1(b) Another reading.")
    with new_session() as db:
        pid = db.scalar(text("SELECT pg_backend_pid()"))

        def cut():
            with new_session() as other:
                other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
        if moment == "while reading":
            read = lambda image: (cut(), ocr.extract(image))[1]  # noqa: E731
        else:
            read, original = ocr.extract, subs.audit.log

            def cut_before_the_last_record(session, actor, action, *a, **kw):
                if action == "submission.extracted":
                    cut()
                return original(session, actor, action, *a, **kw)
            monkeypatch.setattr(subs.audit, "log", cut_before_the_last_record)
        with pytest.raises(OperationalError):
            subs.run_claimed_processing(db, sid, ocr_fn=read, mode=subs.REPLACE)
    monkeypatch.undo()

    assert _answers(sid) == before and _sub_state(sid)[0] == "PROCESSING"
    assert subs.release_interrupted_processing(new_session)  # the next start
    assert _answers(sid) == before and _sub_state(sid)[0] == "FAILED"


# ---------- changing the maximum marks of a question that is being reviewed or published ----------
def _marked(c, accept=("Q1a", "Q1b")):
    sid, rid = _confirmed(c)
    assert c.post(f"/submissions/{sid}/evaluate", params={"sync": "true"}, headers=F).status_code == 202
    ids = {r["subquestion"]: uuid.UUID(r["id"]) for r in c.get(f"/submissions/{sid}", headers=F).json()["responses"]}
    with new_session() as db:
        for full_id in accept:
            review_service.record_review(db, ids[full_id], reviewer="Dr. Rao", action="ACCEPT", final_marks=None)
        db.commit()
        return sid, rid, db.get(m.StudentResponse, rid).subquestion_id


def _lower(db, sqid):
    review_service.change_max_marks(db, db.get(m.SubQuestion, sqid), 3, reason="Typing error", actor="Dr. Rao")


def _run(fn):
    def body():
        with new_session() as db:
            fn(db)
            db.commit()
    return _in_thread(body)


def test_a_new_maximum_waits_for_a_review_in_progress_and_then_outdates_it(pg):
    """Without the submission row, the change would not see the uncommitted review and leave 4 out of 3 in force."""
    sid, rid, sqid = _marked(pg, accept=("Q1b",))
    reviewer = new_session()
    review_service.record_review(reviewer, rid, reviewer="Dr. Rao", action="ACCEPT", final_marks=None)
    t, out = _run(lambda db: _lower(db, sqid))
    t.join(BLOCKED)
    assert t.is_alive(), "the change must wait for the review"
    reviewer.commit()
    reviewer.close()
    t.join(10)
    assert "error" not in out, out
    with new_session() as db:
        marks = review_service.response_marks(db, db.get(m.StudentResponse, rid))
        assert marks["review_outdated"] == {"final_marks": 4, "max_marks": 4} and marks["max_marks"] == 3
        res = db.query(m.AssessmentResult).filter_by(submission_id=sid).one()
        assert (res.status, res.final_total, res.max_total) == ("UNDER_REVIEW", None, 5)


def test_a_review_waits_for_a_new_maximum_in_progress_and_is_then_refused(pg):
    sid, rid, sqid = _marked(pg, accept=("Q1b",))
    editor = new_session()
    _lower(editor, sqid)
    t, out = _run(lambda db: review_service.record_review(db, rid, reviewer="Dr. Rao", action="ACCEPT", final_marks=None))
    t.join(BLOCKED)
    assert t.is_alive(), "the review must wait for the change"
    editor.commit()
    editor.close()
    t.join(10)
    assert isinstance(out.get("error"), review_service.ReviewConflictError) and "out of 3" in str(out["error"])
    with new_session() as db:
        assert db.query(m.HumanReview).filter_by(response_id=rid).count() == 0


@pytest.mark.parametrize("first", ["publish", "change"])
def test_a_new_maximum_and_a_publication_never_both_succeed(pg, first):
    sid, rid, sqid = _marked(pg)
    steps = {"publish": lambda db: review_service.publish_result(db, sid, reviewer="Dr. Rao"),
             "change": lambda db: _lower(db, sqid)}
    winner = new_session()
    steps[first](winner)
    t, out = _run(steps["change" if first == "publish" else "publish"])
    t.join(BLOCKED)
    assert t.is_alive(), "the second must wait for the first"
    winner.commit()
    winner.close()
    t.join(10)
    assert isinstance(out.get("error"), (review_service.ReviewConflictError, review_service.ReviewError)), out
    with new_session() as db:
        res = db.query(m.AssessmentResult).filter_by(submission_id=sid).one()
        assert (res.published, db.get(m.SubQuestion, sqid).max_marks) == ((True, 4) if first == "publish" else (False, 3))
        assert res.max_total == (6 if first == "publish" else 5)


def test_two_changes_of_a_maximum_at_once_run_one_after_the_other(pg):
    sid, rid, sqid = _marked(pg)
    runs = [_run(lambda db, v=v: review_service.change_max_marks(db, db.get(m.SubQuestion, sqid), v, reason="r", actor="Dr. Rao"))
            for v in (3, 5, 2)]
    for t, _ in runs:
        t.join(15)
    assert all("error" not in out for _, out in runs), [o for _, o in runs]
    with new_session() as db:
        rows = [a.payload for a in db.query(m.AuditLog).filter_by(action="subquestion.max_marks_changed").order_by(m.AuditLog.created_at)]
        chain = [rows[0]["from"]] + [r["to"] for r in rows]
        assert [r["from"] for r in rows] == chain[:-1] and chain[0] == 4  # each started from what the previous one left
        assert db.get(m.SubQuestion, sqid).max_marks == chain[-1]
        assert db.query(m.HumanReview).filter_by(response_id=rid).one().max_marks == 4


def test_holding_the_sheets_does_not_stop_an_answer_from_being_stored(pg):
    """A new answer row refers to its sheet, for which PostgreSQL takes a key lock. Changing the maximum of a question holds
    every sheet of the assessment, and must not make the reading of one wait for that; changing the sheet itself waits."""
    sid, answer = _confirmed(pg)
    with new_session() as holding, new_session() as other:
        review_service.hold_submissions(holding, holding.get(m.Submission, sid).assessment_id)
        other.execute(text("SET LOCAL lock_timeout = '500ms'"))
        asked = other.get(m.SubQuestion, other.get(m.StudentResponse, answer).subquestion_id)
        new = m.SubQuestion(question_id=asked.question_id, key="z", full_id="Q1z")
        other.add(new)
        other.flush()
        other.add(m.StudentResponse(submission_id=sid, subquestion_id=new.id))
        other.flush()
        with pytest.raises(OperationalError):
            other.execute(update(m.Submission).where(m.Submission.id == sid).values(status="FAILED"))
        other.rollback()


def test_characters_postgresql_refuses_do_not_lose_the_evaluation(pg, monkeypatch):
    import json

    def odd(prompt):
        out = json.loads(fake_llm_factory()(prompt))
        for c in out["criteria"]:
            c["rationale"] = "a\x00b\ud800c"
        return json.dumps(out)
    monkeypatch.setattr(text_evaluator, "_default_llm", odd)
    sheet = run(pg, submit(pg, setup_assessment(pg)))
    assert [r["ai_marks"] for r in sheet["responses"]] == [4, 2]
    assert sheet["responses"][0]["criteria"][0]["evidence"]["rationale"] == "abc"
