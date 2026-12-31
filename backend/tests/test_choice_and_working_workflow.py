"""Choice questions, mathematical working and code in the evaluation workflow, from the uploaded question paper to the published
result. The rules themselves are tested in test_choice_evaluator and test_arithmetic.

Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is that of test_assessment_access; the AI is
scripted. Made-up people only."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import ocr_service, orchestrator, text_evaluator
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR, fake_llm_factory, png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)

PAPER = ("Q1 Which protocol opens a connection first? [1 mark]\n(a) UDP\n(b) TCP\n(c) IP\n(d) ARP\n"
         "Q2 Calculate 12 * 5 minutes in seconds. [1 mark]\n(a) 60 s\n(b) 3600 s\n(c) 300 s\n"
         "Q3 Calculate the time to send 1000 bits at 100 bit/s. [4 marks]\n"
         "Q4 Write a function that returns the larger of two numbers. [2 marks]\n")
ANSWERS = "Q1 (b) TCP\nQ2 b\nQ3 t = 1000 / 100 = 10 s\nQ4 def larger(a, b):\n    return a if a > b else b\n"
RUBRIC = ("Q1\n- Correct option (1 mark)\nQ2\n- Correct option (1 mark)\n"
          "Q3\n- Right formula (2 marks)\n- Right result with its unit (2 marks) (partial credit)\nQ4\n- Returns the larger number (2 marks)\n")
SHEET = {"Q1": "b", "Q2": "(c) 300 s", "Q3": "t = 1000 / 100 = 10 s", "Q4": "def larger(a, b):\n    return max(a, b)"}


@pytest.fixture()
def paper(world, monkeypatch):
    """Returns run(answers) -> the answers by question, after evaluation. `run.calls`: what the AI was asked."""
    alice, calls = world["alice"], []
    aid = alice.post("/assessments", json={"subject_code": "CN", "subject_name": "Computer Networks", "title": "Mixed paper"}).json()["id"]
    for kind, text in (("question_paper", PAPER), ("model_answer", ANSWERS), ("rubric", RUBRIC)):
        r = alice.post(f"/assessments/{aid}/documents", data={"kind": kind}, files={"file": (f"{kind}.txt", text.encode())})
        assert r.status_code == 201, r.text
    assert alice.post(f"/assessments/{aid}/approve").status_code == 200
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=calls))

    def run(answers=None, llm=None):
        if llm:
            monkeypatch.setattr(text_evaluator, "_default_llm", llm)
        ocr_service.set_ocr_backend(FakeOCR("\n".join(f"{q} {a}" for q, a in {**SHEET, **(answers or {})}.items())))
        ocr_service.clear_ocr_cache()
        r = alice.post(f"/assessments/{aid}/submissions", data={"roll_no": "R050", "student_name": "Made Up"}, files={"file": ("s.png", png(50))})
        run.sid = r.json()["submission_id"]
        for step in ("process", "confirm-ocr", "evaluate"):
            r = alice.post(f"/submissions/{run.sid}/{step}", params={"sync": "true"})
            assert r.status_code in (200, 202), r.text
        return run.view()

    def view():
        return {r["subquestion"]: r for r in alice.get(f"/submissions/{run.sid}").json()["responses"]}
    run.view, run.calls, run.sid = view, calls, None
    return run


def down(_prompt):
    raise GeminiUnavailableError("down")


def disagreeing_on_c2():
    """The first reading of each answer finds every criterion met, the second one not the second criterion."""
    asked = []

    def llm(prompt):
        asked.append(str(prompt))
        return fake_llm_factory({"C2": "INCORRECT"} if asked.count(str(prompt)) == 2 else {})(prompt)
    return llm


def steps(r):
    return r["history"][0]["workflow"]["steps"]


# ---------- choice questions ----------
def test_a_choice_is_compared_by_fixed_rules_and_the_ai_is_not_asked(paper):
    got = paper()
    right, wrong = got["Q1"], got["Q2"]
    assert (right["ai_marks"], wrong["ai_marks"]) == (1, 0) and right["by_rules"] and wrong["by_rules"]
    assert "Option c was chosen; the model answer is option b." == wrong["criteria"][0]["evidence"]["rationale"]
    assert wrong["plan"]["type"] == "MCQ"  # although its question says "calculate"
    assert steps(right) == ["load_answer", "check_material", "plan_evaluation", "compare_option", "store_proposal", "assess_confidence",
                            "offer_as_candidate", "record_outcome"]
    assert right["provenance"]["model"] == "fixed rules" and right["provenance"]["prompt_version"] == "choice-rules-v2"
    assert not any("opens a connection" in call or "in seconds" in call for call in paper.calls)


def test_a_person_still_decides_a_choice(paper, world):
    r = paper()["Q1"]
    assert r["final_marks"] is None and not r["reviewed"]
    assert world["alice"].post(f"/submissions/{paper.sid}/publish").status_code == 422
    assert world["alice"].post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}).status_code == 200
    assert paper.view()["Q1"]["final_marks"] == 1


@pytest.mark.parametrize("text", ["b or c", "b) UDP", "6", "TCP is wrong"])
def test_a_choice_that_cannot_be_read_gets_no_marks_and_never_0(paper, world, text):
    r = paper({"Q1": text})["Q1"]
    assert r["ai_marks"] is None and r["criteria"][0]["awarded"] is None and r["needs_review"]
    assert "OPTION_UNCLEAR" in r["review_reasons"] and "EVALUATOR_NOT_IMPLEMENTED" not in r["review_reasons"]
    assert "read it on the sheet" in r["plan"]["tasks"][0]["reason"]
    assert world["alice"].post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}).status_code == 422
    with new_session() as db:  # nor in the sheet's total
        assert db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(paper.sid)).one().ai_total is None


def test_a_choice_without_an_answer_is_a_missing_answer(paper):
    r = paper({"Q1": ""})["Q1"]
    assert r["ai_marks"] is None and "ANSWER_NOT_FOUND" in r["review_reasons"] and "OPTION_UNCLEAR" not in r["review_reasons"]


def test_a_corrected_text_is_compared_again(paper, world):
    r = paper({"Q1": "6"})["Q1"]
    alice = world["alice"]
    assert alice.request("PATCH", f"/responses/{r['id']}/text", json={"text": "b"}).status_code == 200
    alice.post(f"/submissions/{paper.sid}/confirm-ocr")
    assert alice.post(f"/submissions/{paper.sid}/evaluate", params={"sync": "true"}).status_code == 202
    assert paper.view()["Q1"]["ai_marks"] == 1


def test_a_changed_model_answer_makes_the_comparison_outdated(paper, world):
    r = paper()["Q1"]
    alice, aid = world["alice"], world["alice"].get(f"/submissions/{paper.sid}").json()["assessment_id"]
    item = next(x for x in alice.get(f"/assessments/{aid}").json()["items"] if x["full_id"] == "Q1")
    assert alice.request("PATCH", f"/assessments/{aid}/subquestions/{item['id']}", json={"model_answer": "(c) IP"}).status_code == 200
    assert alice.post(f"/assessments/{aid}/approve").status_code == 200
    assert paper.view()["Q1"]["ai_outdated"] == ["model answer"]
    assert alice.post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}).status_code == 422
    assert alice.post(f"/submissions/{paper.sid}/evaluate", params={"sync": "true"}).status_code == 202
    assert paper.view()["Q1"]["ai_marks"] == 0


def test_a_choice_needs_no_ai_and_no_pictures(paper, monkeypatch):
    """The provider is down and drawings are on: the choice is still compared, the rest fails as before."""
    monkeypatch.setenv("VISUAL_EVALUATION_ENABLED", "true")
    monkeypatch.setenv("WORKING_EVALUATION_ENABLED", "true")
    got = paper(llm=down)
    assert got["Q1"]["ai_marks"] == 1 and got["Q3"]["ai_marks"] is None and "EVALUATOR_FAILED" in got["Q3"]["review_reasons"]


# ---------- mathematical working and code ----------
@pytest.mark.parametrize("setting", [None, "", "false", "perhaps"])
def test_working_is_not_judged_unless_it_is_clearly_switched_on(paper, monkeypatch, setting):
    monkeypatch.delenv("WORKING_EVALUATION_ENABLED", raising=False)
    if setting is not None:
        monkeypatch.setenv("WORKING_EVALUATION_ENABLED", setting)
    got = paper()
    for q in ("Q3", "Q4"):
        assert got[q]["ai_marks"] is None and got[q]["no_evaluator"] and "EVALUATOR_NOT_IMPLEMENTED" in got[q]["review_reasons"]
        assert "WORKING_EVALUATION_ENABLED" in got[q]["plan"]["tasks"][0]["reason"]
    assert paper.calls == []


def test_working_is_read_twice_with_its_own_rules_and_always_goes_to_a_person(paper, monkeypatch):
    monkeypatch.setenv("WORKING_EVALUATION_ENABLED", "true")
    got = paper()
    for q, kind, says in (("Q3", "MATH", "mathematical working"), ("Q4", "CODE", "Nobody has run it")):
        r = got[q]
        assert r["plan"]["type"] == kind and [(t["evaluator"], t["status"]) for t in r["plan"]["tasks"]] == [(kind, "DONE")]
        assert r["ai_marks"] == r["max_marks"] and r["needs_review"] and "JUDGED_FROM_WORKING" in r["review_reasons"]
        assert r["final_marks"] is None and len(r["readings"]) == 2 and "flag_for_person" in steps(r)
        assert r["provenance"]["prompt_version"] == f"{text_evaluator.PROMPT_VERSION}+{kind.lower()}"
        asked = [c for c in paper.calls if r["question_text"].split("[")[0].strip() in c]
        assert len(asked) == 2 and all(says in c.rules for c in asked)


def test_differing_readings_of_working_propose_nothing(paper, monkeypatch):
    monkeypatch.setenv("WORKING_EVALUATION_ENABLED", "true")
    r = paper(llm=disagreeing_on_c2())["Q3"]
    assert r["ai_marks"] is None and r["readings_differ"] == ["C2"] and "READINGS_DIFFER" in r["review_reasons"]


def test_a_mixed_answer_is_one_reading_with_every_rule_it_needs(paper, monkeypatch):
    monkeypatch.setenv("WORKING_EVALUATION_ENABLED", "true")
    r = paper({"Q4": "def larger(a, b):\n    x = 3 + 4\n    y = 5 * 2\n    return max(a, b)"})["Q4"]
    assert r["plan"]["type"] == "MIXED" and [t["evaluator"] for t in r["plan"]["tasks"]] == ["TEXT"]
    assert r["provenance"]["prompt_version"].endswith("+math+code") and "EVALUATOR_NOT_IMPLEMENTED" not in r["review_reasons"]


def test_the_prompt_of_a_plain_answer_is_the_same_as_before():
    given = dict(question="q", student_answer="a", model_answer="m", criteria=[{"code": "C1", "description": "d", "expected_concepts": []}], context=[])
    plain = text_evaluator.build_prompt(text_evaluator.EvalInput(**given))
    assert not any(rules[:40] in plain.rules for rules in text_evaluator.WORKING_RULES.values())
    assert text_evaluator.PROMPT_VERSION == "text-evidence-v3"  # stored evaluations of plain answers stay comparable


# ---------- sums ----------
def test_a_sum_that_does_not_add_up_is_shown_and_changes_no_marks(paper, monkeypatch):
    monkeypatch.setenv("WORKING_EVALUATION_ENABLED", "true")
    r = paper({"Q3": "t = 1000 / 100 = 100 s"})["Q3"]
    assert r["sums_that_differ"] == ["1000 / 100 = 100 s"] and "SUM_DIFFERS" in r["review_reasons"] and r["ai_marks"] == 4


def test_a_sum_is_checked_without_the_ai_too(paper):
    got = paper({"Q3": "t = 1000 / 100 = 100 s"})
    assert got["Q3"]["sums_that_differ"] and got["Q3"]["ai_marks"] is None
    assert got["Q1"]["sums_that_differ"] == [] and "SUM_DIFFERS" not in got["Q1"]["review_reasons"]


def test_no_way_through_the_workflow_leads_from_the_fixed_rules_to_the_ai():
    after = {}
    for e in orchestrator.GRAPH.get_graph().edges:
        after.setdefault(e.source, set()).add(e.target)
    assert after["compare_option"] == {"store_proposal"} and "compare_option" in after["plan_evaluation"]
