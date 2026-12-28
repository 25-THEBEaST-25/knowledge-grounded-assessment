"""What an answer is out of is the question's own maximum, and students read only an approved rubric.

The bugs: when a rubric added up to less than the question's marks, an answer the AI had evaluated was out of the rubric's
total, and one marked by hand was out of the question's. Two students with the same question got different maximums, and
the first could not be given full marks. And a rubric uploaded again left its question approved: it could reach students
with a published result before anyone had approved it.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with Q1a (4 marks) and Q1b (2 marks). Made-up people only."""
import uuid

import pytest

from backend.app import cli
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import ocr_service
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR, png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_max_marks_integrity import aid, answer, approve, edit, everything, item, publish, review, sid, student_result, view


@pytest.fixture()
def short_rubric(world):
    """Q1a is out of 6, its rubric adds up to 4, and the AI has given all 4."""
    assert edit(world, max_marks=6, marks_reason="The paper says 6").status_code == 200
    approve(world)
    assert item(world)["issues"] == ["RUBRIC_TOTAL_DIFFERS_FROM_MAX_MARKS"]  # the owner is told
    return world


def by_hand(w):
    """Another student's sheet, never evaluated by the AI."""
    new = w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": "R070", "student_name": "P"},
                          files={"file": ("s.png", png(44))}).json()["submission_id"]
    assert w["alice"].post(f"/submissions/{new}/process", params={"sync": "true"}).status_code == 202
    return w["alice"].get(f"/submissions/{new}").json()


def test_every_student_is_marked_out_of_the_same_maximum(short_rubric):
    other = next(r for r in by_hand(short_rubric)["responses"] if r["subquestion"] == "Q1a")
    assert answer(short_rubric)["max_marks"] == other["max_marks"] == 6
    assert answer(short_rubric)["ai_marks"] == 4  # the AI can only propose what the rubric gives


def test_a_person_can_give_full_marks_and_the_student_reads_the_questions_maximum(short_rubric):
    assert review(short_rubric, action="MODIFY", final_marks=6.5, comment="x").status_code == 422
    assert review(short_rubric, action="MODIFY", final_marks=6, comment="Complete").status_code == 200
    assert review(short_rubric, "Q1b", action="ACCEPT").status_code == 200
    assert publish(short_rubric).status_code == 200
    result = student_result(short_rubric)[0]
    assert (result["final_total"], result["max_total"]) == (8, 8)
    assert {q["subquestion"]: q["max_marks"] for q in result["questions"]} == {"Q1a": 6, "Q1b": 2}


def test_a_result_published_out_of_the_rubrics_total_is_listed_and_never_changed(short_rubric, capsys):
    """As an earlier version published it: 4 out of 4, and 6 out of 6 in total."""
    assert review(short_rubric, action="ACCEPT").status_code == 200 and review(short_rubric, "Q1b", action="ACCEPT").status_code == 200
    assert publish(short_rubric).status_code == 200
    with new_session() as db:
        db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(sid(short_rubric))).one().max_total = 6
        db.commit()
    before, shown = everything(), student_result(short_rubric)[0]
    assert shown["max_total"] == 6 and {q["subquestion"]: q["max_marks"] for q in shown["questions"]} == {"Q1a": 4, "Q1b": 2}
    assert cli.main(["check-marks"]) == 0
    out = capsys.readouterr().out
    assert f"{sid(short_rubric)} (published)" in out and "6 out of 6" in out and "6 out of 8" in out
    assert everything() == before


def test_a_rubric_that_adds_up_to_more_still_never_exceeds_the_question(world):
    assert edit(world, max_marks=3, marks_reason="The paper says 3").status_code == 200
    approve(world)
    r = answer(world)
    assert (r["ai_marks"], r["ai_marks_before_limit"], r["max_marks"]) == (3, 4, 3)


def test_a_question_without_a_maximum_is_out_of_its_rubric(world):
    with new_session() as db:
        db.get(m.SubQuestion, uuid.UUID(item(world)["id"])).max_marks = None
        db.commit()
    assert answer(world)["max_marks"] == 4 and view(world)["result"]["max_total"] == 6


# ---------- a rubric uploaded again ----------
def test_a_rubric_nobody_approved_does_not_reach_a_student(world):
    """Q2 has no rubric yet, so a new one is accepted; its sheet is marked by hand."""
    def upload(kind, text):
        r = world["alice"].post(f"/assessments/{aid(world)}/documents", data={"kind": kind}, files={"file": ("q2.txt", text.encode())})
        assert r.status_code == 201, r.text
    upload("question_paper", "Q2 Name the port of HTTPS. [1 mark]\n")
    upload("model_answer", "Q2 443\n")
    approve(world)
    ocr_service.set_ocr_backend(FakeOCR("Q2 It is 443."))
    ocr_service.clear_ocr_cache()
    sheet = by_hand(world)
    for r in sheet["responses"]:
        assert world["alice"].post(f"/responses/{r['id']}/review", json={"action": "MODIFY", "final_marks": 1, "comment": "x"}).status_code == 200
    upload("rubric", "Q2\n- Says anything at all (1 mark)\n")
    assert not item(world, "Q2")["approved"] and item(world, "Q1a")["approved"]
    r = world["alice"].post(f"/submissions/{sheet['id']}/publish")
    assert r.status_code == 409 and "Q2" in r.json()["detail"]
    approve(world)
    assert world["alice"].post(f"/submissions/{sheet['id']}/publish").status_code == 200
