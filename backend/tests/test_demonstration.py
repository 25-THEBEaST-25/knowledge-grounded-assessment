"""The class of docs/DEMO.md through the application: what the guide promises an audience is what comes out. The outside services
are stand-ins, and faculty give the marks of the guide, so nothing here depends on what an AI says."""
import hashlib
import re
from pathlib import Path

import pytest

from backend.app.services import ocr_service, text_evaluator
from backend.scripts import demo_seed
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_attainment import set_rule
from backend.tests.test_course_plans_api import add_outcome, map_question, new_plan, strength
from backend.tests.test_programmes_api import change

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "DEMO.md").read_text(encoding="utf-8")


def rows(first: str) -> list:
    """The cells of the guide's table rows whose first cell matches."""
    lines = [[c.strip(" `") for c in line.strip("| \n").split("|")] for line in GUIDE.splitlines() if line.startswith("|")]
    return [cells for cells in lines if re.fullmatch(first, cells[0])]


@pytest.fixture
def ok():
    def check(response):
        assert response.status_code in (200, 201, 202), response.text
        return response.json()
    return check


def test_the_guide_has_the_class_and_its_marks():
    assert {r[0]: tuple(map(int, r[2].split(","))) for r in rows(r"23CS\d+")} == demo_seed.FINAL_MARKS
    assert set(demo_seed.CLASS) == set(demo_seed.FINAL_MARKS)


def test_the_demonstration_gives_the_figures_of_the_guide(world, tmp_path, ok):
    alice = world["alice"]
    demo_seed.write_samples(tmp_path)
    lines = {}
    for roll_no, written in demo_seed.CLASS.items():
        lines[hashlib.sha256((tmp_path / "class" / f"{roll_no}.png").read_bytes()).hexdigest()] = written

    class Reader:
        engine_name = "fake"

        def extract(self, image):
            return ocr_service.build_result([ocr_service.OCRLine(t, 0.95, [40, 40 + 60 * i, 900, 80 + 60 * i])
                                             for i, t in enumerate(lines[hashlib.sha256(image).hexdigest()])], "fake")
    ocr_service.set_ocr_backend(Reader())

    a = ok(alice.post("/assessments", json={"subject_code": "DEMO-CN", "subject_name": "Computer Networks (demo)", "title": "Demo"}))["id"]
    for kind, (name, text) in demo_seed.DOCS.items():
        ok(alice.post(f"/assessments/{a}/documents", data={"kind": kind}, files={"file": (name, text.encode())}))
    assert ok(alice.post(f"/assessments/{a}/approve"))["rag"]["status"] == "INDEXED"

    w = {"alice": alice}

    def figures(method):
        ok(change(w, "method", {"method": method}))
        cos = {o["code"]: f"{o['reached']} of {o['students']} students, level {o['level']}"
               for o in ok(alice.get(f"/course-plans/{w['plan']}/attainment"))["outcomes"]}
        return {**cos, **{o["code"]: f"{o['value']:g}" for o in ok(alice.get(f"/course-plans/{w['plan']}/programme-attainment"))["outcomes"]}}

    def course_plan():
        plan = w["plan"] = new_plan(alice, "DEMO-CN")["id"]
        questions = {q["question"]: q["id"] for of in ok(alice.get(f"/course-plans/{plan}/questions"))["assessments"] for q in of["questions"]}
        cos = [add_outcome(alice, plan, "CO1"), add_outcome(alice, plan, "CO2")]
        ok(map_question(alice, plan, questions["Q1a"], cos[0])), ok(map_question(alice, plan, questions["Q1b"], cos[1]))
        set_rule(w, 50, 40, 60, 80)
        po, pso = add_outcome(alice, plan, "PO1", "PO"), add_outcome(alice, plan, "PSO1", "PSO")
        for co, outcome, value in ((cos[0], po, 3), (cos[1], po, 1), (cos[1], pso, 2)):
            ok(strength(alice, plan, co, outcome, value))

    course_plan()
    # As the guide says: the four sheets that are prepared, and last the one that is handed in during the presentation.
    for roll_no, marks in [*list(demo_seed.FINAL_MARKS.items())[1:], ("23CS001", demo_seed.FINAL_MARKS["23CS001"])]:
        if roll_no == "23CS001":
            before = figures("weighted_mean")
        content = (tmp_path / "class" / f"{roll_no}.png").read_bytes()
        sid = ok(alice.post(f"/assessments/{a}/submissions", data={"roll_no": roll_no, "student_name": "Made Up"},
                            files={"file": (f"{roll_no}.png", content)}))["submission_id"]
        ok(alice.post(f"/submissions/{sid}/process", params={"sync": "true"}))
        answers = {r["subquestion"]: r for r in ok(alice.get(f"/submissions/{sid}"))["responses"]}
        if roll_no == "23CS003":  # the list stays in the answer, and the missing one is reported
            assert "2. The server replies with SYN-ACK." in answers["Q1a"]["student_text"]
            assert not answers["Q1b"]["detected"] and answers["Q1b"]["needs_review"]
        ok(alice.post(f"/submissions/{sid}/confirm-ocr"))
        ok(alice.post(f"/submissions/{sid}/evaluate", params={"sync": "true"}))
        answers = {r["subquestion"]: r for r in ok(alice.get(f"/submissions/{sid}"))["responses"]}
        assert ("ANSWER_IMITATES_PROMPT" in answers["Q1a"]["review_reasons"]) == (roll_no == "23CS005")
        for question, final in zip(("Q1a", "Q1b"), marks):
            answer = answers[question]
            decision = ({"action": "ACCEPT", "ai_marks": answer["ai_marks"]} if answer["ai_marks"] == final
                        else {"action": "MODIFY", "final_marks": final, "comment": "As in the guide"})
            ok(alice.post(f"/responses/{answer['id']}/review", json=decision))
        ok(alice.post(f"/submissions/{sid}/publish"))

    changes = {r[0].split(",")[0]: (r[1], r[2]) for r in rows("(CO|PO|PSO)[12], before and after.*")}
    after = figures("weighted_mean")
    assert changes == {code: (before[code], after[code]) for code in ("CO1", "CO2", "PO1", "PSO1")}

    plan = w["plan"]
    levels = {o["code"]: (o["share_percent"], o["level"]) for o in ok(alice.get(f"/course-plans/{plan}/attainment"))["outcomes"]}
    assert levels == {"CO1": (60, 2), "CO2": (40, 1)}
    promised = {r[0]: r[2:] for r in rows("(CO|PO|PSO)[12]")}
    assert promised["CO1"] == ["Level 2"] * 2 and promised["CO2"] == ["Level 1"] * 2
    for column, method in enumerate(("weighted_mean", "scaled_strength")):
        ok(change(w, "method", {"method": method}))
        shown = {o["code"]: o["value"] for o in ok(alice.get(f"/course-plans/{plan}/programme-attainment"))["outcomes"]}
        assert shown == {code: float(promised[code][column]) for code in ("PO1", "PSO1")}


def test_the_paper_without_the_ai_shows_what_the_guide_says(world, tmp_path, ok, monkeypatch):
    def no_ai(_prompt):
        raise AssertionError("the AI was asked")
    monkeypatch.setattr(text_evaluator, "_default_llm", no_ai)
    alice = world["alice"]
    demo_seed.write_samples(tmp_path)
    ocr_service.set_ocr_backend(FakeOCR("\n".join(demo_seed.CHOICE_SHEET)))
    a = ok(alice.post("/assessments", json={"subject_code": "DEMO-CN", "subject_name": "Computer Networks (demo)", "title": "Choice"}))["id"]
    for kind, (name, _) in demo_seed.CHOICE_DOCS.items():
        content = (tmp_path / "choice" / name).read_bytes()
        ok(alice.post(f"/assessments/{a}/documents", data={"kind": kind}, files={"file": (name, content)}))
    ok(alice.post(f"/assessments/{a}/approve"))
    sid = ok(alice.post(f"/assessments/{a}/submissions", data={"roll_no": "23CS001", "student_name": "Made Up"},
                        files={"file": ("s.png", (tmp_path / "choice" / "choice_answer_sheet.png").read_bytes())}))["submission_id"]
    for step in ("process", "confirm-ocr", "evaluate"):
        ok(alice.post(f"/submissions/{sid}/{step}", params={"sync": "true"}))
    got = {r["subquestion"]: r for r in ok(alice.get(f"/submissions/{sid}"))["responses"]}
    assert [got[q]["ai_marks"] for q in ("Q1", "Q2", "Q3", "Q4")] == [1, 0, None, None]
    assert "OPTION_UNCLEAR" in got["Q3"]["review_reasons"] and got["Q4"]["sums_that_differ"] == ["1000 / 100 = 100 s"]
    shown = {r[0][:2]: r[1] for r in rows(r"Q[1-4] .*")}
    assert shown["Q1"].startswith("1 of 1") and shown["Q2"].startswith("0 of 1") and shown["Q3"].startswith("No marks") and shown["Q4"].startswith("No marks")
