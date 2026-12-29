"""The AI reads each answer twice, separately, and fixed rules compare the two readings (the consensus judge).

Only readings that agree on every rubric criterion become an AI proposal. If they differ there are no AI marks: never 0,
never an average, never one of the two. Both readings are kept for the person who decides.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with Q1a (C1 1 mark, C2 2 marks with partial credit, C3 1 mark) and Q1b (2 marks).
Made-up people only."""
import json
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import orchestrator, review_service, text_evaluator
from backend.app.services.assessment_engine import EvidenceItem
from backend.app.services.consensus_judge import agreed_evidence, differing_criteria
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import fake_llm_factory
from backend.tests.test_ai_proposals import (NEW_ANSWER, change_model_answer, correct_text, evaluate, marks_and_reviews,
                                             review)
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (world is a fixture)
from backend.tests.test_model_answers import aid, answer, approve, edit, publish, sid, view

Q1A = "three-way handshake"  # only in the prompt for Q1a


def readings(*by_reading, confidences=(0.95, 0.95), calls=None):
    """An evaluator that answers Q1a's readings in turn with these statuses, and everything else with SATISFIED."""
    seen = []

    def llm(prompt):
        if calls is not None:
            calls.append(prompt)
        if Q1A not in prompt:
            return fake_llm_factory()(prompt)
        seen.append(prompt)
        turn = (len(seen) - 1) % len(by_reading)
        given = by_reading[turn]
        if isinstance(given, Exception):
            raise given
        return given if isinstance(given, str) else fake_llm_factory(given, confidence=confidences[turn])(prompt)
    return llm


@pytest.fixture()
def read_as(world, monkeypatch):
    """Evaluate X again with these readings of Q1a."""
    def run(*by_reading, params=None, **kw):
        monkeypatch.setattr(text_evaluator, "_default_llm", readings(*by_reading, **kw))
        r = evaluate(world, **({"force": "true"} if params is None else params))
        assert r.status_code == 202, r.text
        return r.json()
    return run


def test_readings_that_differ_on_one_criterion_propose_no_marks(world, read_as):
    read_as({}, {"C2": "MISSING"})
    r = answer(world)
    assert r["ai_marks"] is None and all(c["awarded"] is None for c in r["criteria"])
    assert view(world)["result"]["ai_total"] is None  # no partial total from Q1b alone
    assert answer(world, "Q1b")["ai_marks"] == 2


def test_a_disagreement_cannot_be_accepted_and_a_person_decides(world, read_as):
    read_as({}, {"C2": "MISSING"})
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 422 and "two AI readings" in refused.json()["detail"] and "C2" in refused.json()["detail"]
    assert review(world, "Q1b", action="ACCEPT").status_code == 200
    assert publish(world).status_code == 422 and view(world)["result"]["final_total"] is None  # nobody decided Q1a
    assert review(world, action="MODIFY", final_marks=4).status_code == 422  # a decision needs its reason
    assert review(world, action="MODIFY", final_marks=4, comment="SYN-ACK is there").status_code == 200  # either reading's marks
    r = answer(world)
    assert r["final_marks"] == 4 and r["reviews"][-1]["ai_marks"] is None and not r["accepted_failed_evaluation"]
    assert publish(world).status_code == 200 and view(world)["result"]["final_total"] == 6


def test_both_readings_are_kept_and_shown_with_the_criteria_that_differ(world, read_as):
    read_as({}, {"C2": "MISSING", "C3": "PARTIAL"}, confidences=(0.95, 0.6))
    r = answer(world)
    assert r["readings_differ"] == ["C2", "C3"]
    assert [x["reading"] for x in r["readings"]] == [1, 2]
    first, second = ({c["code"]: c for c in x["criteria"]} for x in r["readings"])
    assert [first[c]["status"] for c in ("C1", "C2", "C3")] == ["SATISFIED"] * 3
    assert [second[c]["status"] for c in ("C1", "C2", "C3")] == ["SATISFIED", "MISSING", "PARTIAL"]
    assert first["C2"]["confidence"] == 0.95 and second["C2"]["confidence"] == 0.6
    assert first["C2"]["text"] == "The client sends SYN" and first["C2"]["quote_in_answer"] and first["C2"]["rationale"]
    assert "READINGS_DIFFER" in r["review_reasons"] and "MISSING_EVIDENCE" not in r["review_reasons"]
    assert not r["no_evaluator"] and r["plan"]["status"] == "DONE"
    logged = [x for x in world["alice"].get(f"/assessments/{aid(world)}/audit").json() if x["action"] == "response.readings_differ"]
    assert len(logged) == 1 and logged[0]["payload"]["ai_total"] is None and logged[0]["payload"]["criteria"] == ["C2", "C3"]


def test_neither_reading_is_scored_when_they_differ(world, read_as):
    """The rules never see such evidence, so not even a flag of one reading (UNCERTAIN_EVIDENCE) becomes the answer's."""
    read_as({}, {"C2": "UNCERTAIN"}, confidences=(0.95, 0.6))
    assert answer(world)["review_reasons"] == ["LOW_OVERALL_CONFIDENCE", "READINGS_DIFFER"]


def test_scores_that_exist_beside_a_disagreement_are_still_no_proposal(world, read_as):
    """The second line of defence: whatever stored them, marks the readings did not agree on count nowhere."""
    read_as({}, {"C2": "MISSING"})
    rid = uuid.UUID(answer(world)["id"])
    with new_session() as db:
        assert db.query(m.CriterionScore).filter_by(response_id=rid).count() == 0
        for c in db.get(m.SubQuestion, db.get(m.StudentResponse, rid).subquestion_id).rubric.criteria:
            db.add(m.CriterionScore(response_id=rid, criterion_id=c.id, awarded=c.max_marks, max_marks=c.max_marks, confidence=1.0))
        db.flush()
        review_service.recompute_submission_result(db, uuid.UUID(sid(world)))
        db.commit()
    r = answer(world)
    assert r["ai_marks"] is None and view(world)["result"]["ai_total"] is None
    assert all(c["awarded"] is None for c in r["criteria"])
    assert review(world, action="ACCEPT").status_code == 422

def test_a_reading_that_contradicts_itself_agrees_with_nothing(world, read_as):
    """One status per criterion is what the rules compare: C2 twice, satisfied and missing, is no judgement of C2."""
    both = json.loads(fake_llm_factory()('"code": "C1" "code": "C2" "code": "C2" "code": "C3"'))
    both["criteria"][2]["status"] = "MISSING"
    read_as(json.dumps(both))
    r = answer(world)
    assert r["ai_marks"] is None and r["readings_differ"] == ["C2"]
    assert [c["status"] for c in r["readings"][0]["criteria"] if c["code"] == "C2"] == ["SATISFIED", "MISSING"]


# ---------- the judge's rules ----------
def reading(*criteria):
    return [EvidenceItem(code, status, confidence, f"{code}-{confidence}") for code, status, confidence in criteria]


@pytest.mark.parametrize("second,expected", [
    ([("C1", "SATISFIED", 0.2), ("C2", "PARTIAL", 0.9)], []),  # the confidence is not compared
    ([("C1", "SATISFIED", 0.9), ("C2", "MISSING", 0.9)], ["C2"]),
    ([("C1", "UNCERTAIN", 0.9), ("C2", "INCORRECT", 0.9)], ["C1", "C2"]),
    ([("C1", "SATISFIED", 0.9)], ["C2"]),  # not judged is not the same as any status
], ids=["agree", "one", "both", "left out"])
def test_what_counts_as_a_difference(second, expected):
    assert differing_criteria([reading(("C1", "SATISFIED", 0.9), ("C2", "PARTIAL", 0.9)), reading(*second)]) == expected


def test_missing_and_incorrect_differ_although_both_earn_nothing():
    assert differing_criteria([reading(("C1", "MISSING", 0.9)), reading(("C1", "INCORRECT", 0.9))]) == ["C1"]


def test_agreeing_readings_are_as_sure_as_the_less_sure_one():
    items = agreed_evidence([reading(("C1", "SATISFIED", 0.9), ("C2", "MISSING", 0.5)),
                             reading(("C1", "SATISFIED", 0.6), ("C2", "MISSING", 0.8))])
    assert [(i.code, i.confidence) for i in items] == [("C1", 0.6), ("C2", 0.5)]


# ---------- readings that agree ----------
def test_readings_that_agree_propose_marks_once(world, read_as):
    calls = []
    read_as({"C2": "PARTIAL"}, {"C2": "PARTIAL"}, confidences=(0.95, 0.8), calls=calls)
    r = answer(world)
    assert r["ai_marks"] == 3 and [c["awarded"] for c in r["criteria"]] == [1, 1, 1]  # one award each, not two
    assert r["readings_differ"] == [] and len(r["readings"]) == 2 and "READINGS_DIFFER" not in r["review_reasons"]
    assert r["evaluator_confidence"] == 0.8 and view(world)["result"]["ai_total"] == 5
    asked = [p for p in calls if Q1A in p]
    assert len(asked) == 2 and asked[0] == asked[1]  # the second reading is not told about the first
    assert review(world, action="ACCEPT").status_code == 200 and answer(world)["final_marks"] == 3


def test_a_made_up_quote_in_either_reading_is_flagged(world, read_as):
    invented = json.loads(fake_llm_factory()('"code": "C1" "code": "C2" "code": "C3"'))
    invented["criteria"][1]["evidence"] = "words nobody wrote"
    for by_reading in ((json.dumps(invented), {}), ({}, json.dumps(invented))):
        read_as(*by_reading)
        r = answer(world)
        assert r["ai_marks"] == 4 and "QUOTE_NOT_IN_ANSWER" in r["review_reasons"]


# ---------- a reading that fails ----------
@pytest.mark.parametrize("failure", [GeminiUnavailableError("quota"), "not json", json.dumps({"criteria": []})],
                         ids=["provider", "malformed", "incomplete"])
@pytest.mark.parametrize("position", ["first", "second"])
def test_one_failed_reading_fails_the_evaluation(world, read_as, failure, position):
    out = read_as(*([failure, {}] if position == "first" else [{}, failure]))
    assert out["failed"] >= 1
    r = answer(world)
    assert r["plan"]["status"] == "FAILED" and r["ai_marks"] is None and r["readings"] == [] and r["readings_differ"] == []
    assert "EVALUATOR_FAILED" in r["review_reasons"] and all(c["awarded"] is None for c in r["criteria"])
    assert view(world)["result"]["ai_total"] is None
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 422 and "failed" in refused.json()["detail"]

    read_as({}, params={})  # not forced: a failed evaluation is tried again
    assert answer(world)["ai_marks"] == 4


# ---------- a change while the answer is read ----------
@pytest.mark.parametrize("during", [1, 2], ids=["first reading", "second reading"])
def test_material_changed_between_the_readings_discards_both(world, during):
    before = marks_and_reviews()
    calls = []

    def llm(prompt):
        calls.append(prompt)
        if len(calls) == during:
            db.commit()  # SQLite has one writer: let the other request through, as PostgreSQL does
            change_model_answer(world)
        return fake_llm_factory({"C2": "MISSING"})(prompt)

    with new_session() as db:
        with pytest.raises(orchestrator.StaleEvaluationError):
            orchestrator.evaluate_response(db, uuid.UUID(answer(world)["id"]), llm=llm, force=True)
        db.rollback()
    assert len(calls) == 2 and calls[0] == calls[1] and NEW_ANSWER not in calls[1]  # both read the same texts
    after = marks_and_reviews()
    assert after["criterion_scores"] == before["criterion_scores"] and after["evaluation_results"] == before["evaluation_results"]


def test_an_answer_corrected_between_the_readings_discards_both(world):
    before = marks_and_reviews()
    calls, rid = [], uuid.UUID(answer(world)["id"])

    def llm(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            db.commit()
            correct_text(world, "Another text.")
        return fake_llm_factory()(prompt)

    with new_session() as db:
        with pytest.raises(orchestrator.StaleEvaluationError):
            orchestrator.evaluate_response(db, rid, llm=llm, force=True)
        db.rollback()
    after = marks_and_reviews()
    assert after["criterion_scores"] == before["criterion_scores"] and after["evaluation_results"] == before["evaluation_results"]


# ---------- after a disagreement ----------
def test_a_disagreement_is_a_finished_evaluation_that_only_a_forced_run_repeats(world, read_as):
    """Evaluating the sheet again must not quietly try until the readings agree."""
    read_as({}, {"C2": "MISSING"})
    calls = []
    assert read_as({}, params={}, calls=calls)["skipped"] == 2 and calls == []
    assert answer(world)["readings_differ"] == ["C2"]

    read_as({"C2": "MISSING"})
    r = answer(world)
    assert r["ai_marks"] == 2 and r["readings_differ"] == [] and len(r["readings"]) == 2
    assert [(h["current"], h["readings_differ"]) for h in r["history"]] == [(True, []), (False, ["C2"]), (False, [])]
    assert review(world, action="ACCEPT").status_code == 200


def test_a_disagreement_after_an_accepted_proposal_changes_no_final_marks(world, read_as):
    accept_all(world["alice"], world["X"])
    read_as({}, {"C2": "MISSING"})
    r = answer(world)
    assert r["final_marks"] == 4 and r["reviewed"] and r["ai_marks"] is None and not r["accepted_failed_evaluation"]
    assert view(world)["result"]["ai_total"] is None
    assert review(world, action="ACCEPT").status_code == 422
    with new_session() as db:
        assert review_service.accepted_unjudged_answers(db) == []  # check-results: a person accepted a real proposal


def test_a_corrected_answer_is_read_again(world, read_as):
    read_as({}, {"C2": "MISSING"})
    correct_text(world, "SYN, SYN-ACK, ACK.")
    r = answer(world)
    assert r["readings"] == [] and r["readings_differ"] == []  # they judged another text
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 422 and "not been evaluated since" in refused.json()["detail"]
    assert world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr").status_code == 200
    read_as({}, params={})
    assert answer(world)["ai_marks"] == 4


def test_readings_from_before_a_changed_model_answer_are_marked_outdated_and_read_again(world, read_as):
    read_as({}, {"C2": "MISSING"})
    change_model_answer(world)
    assert answer(world)["ai_outdated"] == ["model answer"] and answer(world)["readings_differ"] == ["C2"]
    assert read_as({}, params={})["evaluated"] == 1
    assert answer(world)["ai_marks"] == 4 and answer(world)["ai_outdated"] == []


def test_a_disagreement_that_arrives_while_accept_is_sent_wins(world, monkeypatch):
    """ACCEPT read the earlier proposal, then the new evaluation committed: marks nobody proposes any more are not accepted."""
    rid = uuid.UUID(answer(world)["id"])
    hold = review_service._hold_submission_unless_processing

    def evaluated_meanwhile(db, submission_id):
        db.commit()
        with new_session() as other:
            orchestrator.evaluate_response(other, rid, llm=readings({}, {"C2": "MISSING"}), force=True)
            other.commit()
        hold(db, submission_id)

    monkeypatch.setattr(review_service, "_hold_submission_unless_processing", evaluated_meanwhile)
    refused = review(world, action="ACCEPT")
    assert refused.status_code == 409 and "evaluated again" in refused.json()["detail"]
    assert not answer(world)["reviewed"]


# ---------- a question that states no maximum ----------
@pytest.fixture()
def no_stated_maximum(world):
    """Q1a is out of its rubric: 4."""
    with new_session() as db:
        db.get(m.SubQuestion, db.get(m.StudentResponse, uuid.UUID(answer(world)["id"])).subquestion_id).max_marks = None
        db.commit()
    return world


@pytest.mark.parametrize("decision, marks", [({"action": "MODIFY", "final_marks": 3}, 3), ({"action": "REJECT"}, 0)], ids=["marks", "rejected"])
def test_an_answer_the_readings_differ_on_is_still_out_of_its_rubric(no_stated_maximum, read_as, decision, marks):
    w = no_stated_maximum
    read_as({}, {"C2": "MISSING"})
    r = answer(w)
    assert (r["ai_marks"], r["max_marks"], view(w)["result"]["max_total"]) == (None, 4, 6)
    assert review(w, action="MODIFY", final_marks=4.5, comment="x").status_code == 422
    assert review(w, comment="x", **decision).status_code == 200
    assert review(w, "Q1b", action="ACCEPT").status_code == 200 and publish(w).status_code == 200
    result = w["sam"].get("/students/me/results").json()[0]
    assert (result["final_total"], result["max_total"]) == (marks + 2, 6)
    assert [(q["final_marks"], q["max_marks"]) for q in result["questions"]] == [(marks, 4), (2, 2)]
    assert w["sam"].get("/students/me/progress").json()["results"][0]["questions"][0]["max_marks"] == 4


def test_marks_a_person_gave_before_the_readings_differed_still_count(no_stated_maximum, read_as):
    w = no_stated_maximum
    assert review(w, action="MODIFY", final_marks=3, comment="x").status_code == 200
    assert review(w, "Q1b", action="ACCEPT").status_code == 200
    read_as({}, {"C2": "MISSING"})
    r = answer(w)
    assert (r["reviewed"], r["final_marks"], r["max_marks"], r["review_outdated"]) == (True, 3, 4, None)
    assert publish(w).status_code == 200 and view(w)["result"]["final_total"] == 5


# ---------- everyone else ----------
def test_students_never_see_that_the_readings_differed(world, read_as):
    read_as({}, {"C2": "MISSING"})
    assert "differ" not in world["sam"].get("/students/me/results").text
    assert review(world, action="MODIFY", final_marks=3, comment="Order is right").status_code == 200
    assert review(world, "Q1b", action="ACCEPT").status_code == 200 and publish(world).status_code == 200
    shown = world["sam"].get("/students/me/results")
    assert shown.json()[0]["final_total"] == 5
    assert "reading" not in shown.text and "differ" not in shown.text and "ai_" not in shown.text


def test_the_dashboard_counts_it_as_evaluated_and_waiting_for_a_person(world, read_as):
    read_as({}, {"C2": "MISSING"})
    d = world["alice"].get(f"/assessments/{aid(world)}/dashboard").json()
    assert d["question_progress"]["Q1a"] == {"responses": 1, "evaluated": 1, "reviewed": 0, "needs_review": 1}
    assert "READINGS_DIFFER" in next(q for q in d["review_queue"] if q["subquestion"] == "Q1a")["reasons"]
    assert next(x for x in d["results"] if x["submission_id"] == sid(world))["ai_total"] is None


def test_an_answer_that_is_partly_text_can_differ_too(world, read_as):
    assert edit(world, text="Draw the three-way handshake.").status_code == 200 and approve(world).status_code == 200
    correct_text(world, "def handshake():\n    return syn;")
    assert world["alice"].post(f"/submissions/{sid(world)}/confirm-ocr").status_code == 200
    read_as({}, {"C1": "MISSING"})
    r = answer(world)
    assert r["plan"]["type"] == "MIXED" and r["ai_marks"] is None and r["readings_differ"] == ["C1"] and not r["no_evaluator"]


# ---------- the setting ----------
@pytest.mark.parametrize("value", ["false", " OFF ", "0", "no"])
def test_switched_off_reads_once_and_leaves_no_trace_of_a_second_reading(world, read_as, monkeypatch, value):
    monkeypatch.setenv("SECOND_READING_ENABLED", value)
    calls = []
    read_as({"C2": "MISSING"}, {}, calls=calls)
    r = answer(world)
    assert len(calls) == 2 and r["ai_marks"] == 2  # one call for each of the two answers; the second status is never asked for
    assert r["readings"] == [] and r["readings_differ"] == []
    with new_session() as db:
        plan = review_service.current_plan(db, uuid.UUID(r["id"]))
        results = db.query(m.EvaluationResult).filter(m.EvaluationResult.task_id.in_([t.id for t in plan.tasks])).all()
        assert len(results) == 1 and "reading" not in results[0].raw_output
        assert all("readings_differ" not in t.input_ref for t in plan.tasks)


@pytest.mark.parametrize("value", [None, "", "true", "flase"])
def test_it_is_on_unless_clearly_switched_off(world, read_as, monkeypatch, value):
    monkeypatch.delenv("SECOND_READING_ENABLED", raising=False) if value is None else monkeypatch.setenv("SECOND_READING_ENABLED", value)
    read_as({}, {"C2": "MISSING"})
    assert answer(world)["readings_differ"] == ["C2"]


def test_switching_it_off_does_not_turn_an_earlier_disagreement_into_marks(world, read_as, monkeypatch):
    read_as({}, {"C2": "MISSING"})
    monkeypatch.setenv("SECOND_READING_ENABLED", "false")
    assert read_as({}, params={})["skipped"] == 2
    assert answer(world)["ai_marks"] is None and review(world, action="ACCEPT").status_code == 422
    read_as({})
    assert answer(world)["ai_marks"] == 4 and answer(world)["readings_differ"] == []
