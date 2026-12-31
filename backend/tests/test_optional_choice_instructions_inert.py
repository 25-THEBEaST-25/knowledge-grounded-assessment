"""Optional-choice papers ("answer any two of five") are not supported in this release.

The decision: such a paper can be written only as free-text *instructions*, and the instruction text must never change what
the system counts. This module locks that in, because it was the one property not yet covered:

  * every approved question keeps contributing to the total, whatever the instructions say;
  * a person must still decide every answer before a result is published;
  * the total, and therefore every attainment figure derived from it, is inert to the instruction text.

It does NOT test the MCQ ("choice answer") evaluator or the mathematics/code workflows — those are a separate, legitimate
feature covered by test_choice_evaluator and test_choice_and_working_workflow, and nothing here changes them. The mixed paper
(one MCQ, one MCQ, one maths, one code question) and the scripted AI are reused from that module so the two stay in step.

Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set (via the shared fixtures). Made-up people only.
"""
import pytest

from backend.app.services import ocr_service, text_evaluator
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR, fake_llm_factory, png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_choice_and_working_workflow import ANSWERS, PAPER, RUBRIC, SHEET

ANY_TWO = "Answer any two of Q1 to Q4."          # an unsupported optional-choice instruction
ALL_QUESTIONS = "Answer all questions."           # an ordinary instruction
EXPECTED_MAX = {"Q1": 1, "Q2": 1, "Q3": 4, "Q4": 2}   # from RUBRIC: every approved question counts, nothing is optional
FULL_TOTAL = sum(EXPECTED_MAX.values())           # 8


def _build(alice, monkeypatch, instructions):
    """An approved mixed paper with the given student instructions, one submission run through the pipeline. Returns
    (assessment_id, submission_id). Instructions are set after approval and before any submission, so they are not locked yet."""
    calls = []
    aid = alice.post("/assessments", json={"subject_code": "CN", "subject_name": "Computer Networks",
                                           "title": "Mixed paper"}).json()["id"]
    for kind, text in (("question_paper", PAPER), ("model_answer", ANSWERS), ("rubric", RUBRIC)):
        r = alice.post(f"/assessments/{aid}/documents", data={"kind": kind}, files={"file": (f"{kind}.txt", text.encode())})
        assert r.status_code == 201, r.text
    assert alice.post(f"/assessments/{aid}/approve").status_code == 200
    if instructions is not None:
        r = alice.request("PATCH", f"/assessments/{aid}/student-access", json={"instructions": instructions})
        assert r.status_code == 200, r.text
        assert instructions in str(alice.get(f"/assessments/{aid}/student-access").json())  # it really was stored

    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=calls))
    ocr_service.set_ocr_backend(FakeOCR("\n".join(f"{q} {a}" for q, a in SHEET.items())))
    ocr_service.clear_ocr_cache()
    sid = alice.post(f"/assessments/{aid}/submissions", data={"roll_no": "R050", "student_name": "Made Up"},
                     files={"file": ("s.png", png(50))}).json()["submission_id"]
    for step in ("process", "confirm-ocr", "evaluate"):
        assert alice.post(f"/submissions/{sid}/{step}", params={"sync": "true"}).status_code in (200, 202)
    return aid, sid


def _responses(alice, sid):
    return {r["subquestion"]: r for r in alice.get(f"/submissions/{sid}").json()["responses"]}


def _result(alice, sid):
    return alice.get(f"/submissions/{sid}").json()["result"]


def test_answer_any_two_does_not_drop_a_question_and_a_person_still_decides_before_publishing(world, monkeypatch):
    """With "answer any two" instructions every approved question is still counted at its full maximum, publishing is refused
    until a person has decided every answer, and the published total is the sum of all questions - not a chosen subset."""
    alice = world["alice"]
    _aid, sid = _build(alice, monkeypatch, ANY_TWO)

    responses = _responses(alice, sid)
    assert set(responses) == set(EXPECTED_MAX)                                   # no question hidden by the instruction
    assert {q: responses[q]["max_marks"] for q in responses} == EXPECTED_MAX     # each at its full maximum

    assert alice.post(f"/submissions/{sid}/publish").status_code == 422          # nobody has decided yet
    for q, r in responses.items():
        # a clear proposal (the two MCQs) is accepted; an answer nothing judged (maths/code, AI off by default) a person marks
        decision = ({"action": "ACCEPT"} if r["ai_marks"] is not None
                    else {"action": "MODIFY", "final_marks": EXPECTED_MAX[q], "comment": "checked on the sheet"})
        assert alice.post(f"/responses/{r['id']}/review", json=decision).status_code == 200, (q, decision)
    assert alice.post(f"/submissions/{sid}/publish").status_code == 200          # now a person has decided every answer

    result = _result(alice, sid)
    assert result["published"] is True
    assert result["max_total"] == FULL_TOTAL                                     # every question counts towards the total
    # Q1 correct (1) + Q2 wrong (0) + Q3 decided (4) + Q4 decided (2); the point is only that nothing was dropped
    assert result["final_total"] == 1 + 0 + EXPECTED_MAX["Q3"] + EXPECTED_MAX["Q4"]
    assert result["final_total"] is not None and result["final_total"] <= result["max_total"]


@pytest.mark.parametrize("instructions", [ANY_TWO, ALL_QUESTIONS, None], ids=["answer-any-two", "answer-all", "none"])
def test_the_instruction_text_is_inert_to_the_counted_questions_and_the_total(world, monkeypatch, instructions):
    """The counted question set and the maximum total are identical whatever the instructions say. Because every attainment
    figure is final_total / max_total over these same answers (services/attainment.py, class_results.py), an instruction that
    cannot change the total cannot change attainment either."""
    alice = world["alice"]
    _aid, sid = _build(alice, monkeypatch, instructions)

    responses = _responses(alice, sid)
    assert {q: responses[q]["max_marks"] for q in responses} == EXPECTED_MAX
    assert _result(alice, sid)["max_total"] == FULL_TOTAL
