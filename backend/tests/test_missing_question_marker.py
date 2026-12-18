"""A question marker the OCR did not read (e.g. "Q1(b)" lost) leaves that answer's text inside the answer
before it. It must never be presented as a confident mapping: every answer on such a sheet is flagged
UNCERTAIN_QUESTION_MAPPING for faculty review. Sheets where every expected question is found are unchanged."""
from backend.app.services import ocr_service
from backend.app.services.answer_mapping import MISSING_QUESTION_MAPPING_CONFIDENCE, AnswerSheetMapper
from backend.app.services.ocr_service import OCRLine, build_result
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR
from backend.tests.test_assessment_workflow import env, run, setup_assessment, submit  # noqa: F401  (env is a fixture)

Q1A = "Q1(a) The client sends SYN to the server. The server replies with SYN-ACK. Then the client sends ACK."
Q1B_TEXT = "The sliding window limits unacknowledged data in flight, which gives flow control."


def _page(*rows):
    return build_result([OCRLine(t, 0.95, [0, i * 40, 400, i * 40 + 30]) for i, t in enumerate(rows)], "fake")


def test_lost_marker_flags_the_answer_that_absorbed_it(env):
    ocr_service.set_ocr_backend(FakeOCR(f"{Q1A}\n{Q1B_TEXT}"))  # "Q1(b)" was not read
    d = run(env, submit(env, setup_assessment(env)), evaluate="false")
    by = {r["subquestion"]: r for r in d["responses"]}
    assert Q1B_TEXT in by["Q1a"]["student_text"]  # nothing is moved or guessed...
    assert by["Q1a"]["mapping_confidence"] == MISSING_QUESTION_MAPPING_CONFIDENCE
    assert by["Q1a"]["needs_review"] and "UNCERTAIN_QUESTION_MAPPING" in by["Q1a"]["review_reasons"]  # ...but flagged
    assert by["Q1b"]["detected"] is False and "ANSWER_NOT_FOUND" in by["Q1b"]["review_reasons"]


def test_lost_marker_stays_flagged_after_evaluation(env):
    ocr_service.set_ocr_backend(FakeOCR(f"{Q1A}\n{Q1B_TEXT}"))
    d = run(env, submit(env, setup_assessment(env)))
    q1a = next(r for r in d["responses"] if r["subquestion"] == "Q1a")
    assert q1a["needs_review"] and "UNCERTAIN_QUESTION_MAPPING" in q1a["review_reasons"]


def test_complete_sheet_is_not_flagged(env):
    ocr_service.set_ocr_backend(FakeOCR(GOOD_SHEET))
    d = run(env, submit(env, setup_assessment(env)), evaluate="false")
    for r in d["responses"]:
        assert r["mapping_confidence"] == 1.0 and "UNCERTAIN_QUESTION_MAPPING" not in r["review_reasons"]


def test_answers_split_across_pages_are_not_treated_as_missing():
    mapper = AnswerSheetMapper(["Q1a", "Q1b"])
    mapper.add_page(1, _page("Q1(a) first answer"))
    mapper.add_page(2, _page("Q1(b) second answer"))  # Q1(b) is absent from page 1 only
    answers = mapper.answers()
    assert {k: a.mapping_confidence for k, a in answers.items()} == {"Q1a": 1.0, "Q1b": 1.0}


def test_every_answer_on_the_sheet_is_capped_because_the_absorber_is_unknown():
    mapper = AnswerSheetMapper(["Q1", "Q2", "Q3"])
    mapper.add_page(1, _page("Q1. alpha", "beta without its marker", "Q3. gamma"))
    answers = mapper.answers()
    assert set(answers) == {"Q1", "Q3"}
    assert all(a.mapping_confidence == MISSING_QUESTION_MAPPING_CONFIDENCE for a in answers.values())


def test_without_expected_questions_nothing_is_capped():
    mapper = AnswerSheetMapper(None)
    mapper.add_page(1, _page("Q1. alpha", "Q2. beta"))
    assert {k: a.mapping_confidence for k, a in mapper.answers().items()} == {"Q1": 1.0, "Q2": 1.0}
