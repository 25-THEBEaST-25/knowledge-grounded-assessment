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
from backend.app.services import ocr_service, text_evaluator
from backend.app.services.evaluation_service import GeminiUnavailableError
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR, png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_max_marks_integrity import aid, answer, approve, audits, edit, everything, item, publish, review, sid, student_result, view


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


# ---------- a question without a stated maximum is out of its rubric, whatever became of the AI evaluation ----------
def unstate(w, full_id="Q1a"):
    """As a question paper leaves it that does not say "[4 marks]"."""
    with new_session() as db:
        db.get(m.SubQuestion, uuid.UUID(item(w, full_id)["id"])).max_marks = None
        db.commit()


def new_sheet(w, roll, seed):
    """A sheet that was read, and never evaluated by the AI."""
    new = w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": roll, "student_name": "P"},
                          files={"file": ("s.png", png(seed))}).json()["submission_id"]
    assert w["alice"].post(f"/submissions/{new}/process", params={"sync": "true"}).status_code == 202
    return new


def fail_the_evaluation(w, monkeypatch):
    def unavailable(prompt):
        raise GeminiUnavailableError("quota")
    monkeypatch.setattr(text_evaluator, "_default_llm", unavailable)
    assert w["alice"].post(f"/submissions/{sid(w)}/evaluate", params={"sync": "true", "force": "true"}).status_code == 202
    assert answer(w)["plan"]["status"] == "FAILED"


class Sheet:
    """One answer sheet, and the student it belongs to."""

    def __init__(self, w, submission, student):
        self.w, self.id, self.student = w, submission, w[student]

    def view(self):
        return self.w["alice"].get(f"/submissions/{self.id}").json()

    def answer(self, full_id="Q1a"):
        return next(r for r in self.view()["responses"] if r["subquestion"] == full_id)

    def review(self, full_id="Q1a", **body):
        return self.w["alice"].post(f"/responses/{self.answer(full_id)['id']}/review", json=body)

    def publish(self):
        return self.w["alice"].post(f"/submissions/{self.id}/publish")

    def student_reads(self):
        [result] = [r for r in self.student.get("/students/me/results").json() if r["assessment"] == "Quiz X"]
        return (result["final_total"], result["max_total"]), {q["subquestion"]: (q["final_marks"], q["max_marks"]) for q in result["questions"]}


@pytest.fixture(params=["never evaluated", "failed evaluation"])
def without_scores(world, request, monkeypatch):
    """Q1a states no maximum, its rubric adds up to 4, and the AI left no criterion scores."""
    unstate(world)
    if request.param == "never evaluated":
        return Sheet(world, new_sheet(world, "R002", 44), "sue")
    fail_the_evaluation(world, monkeypatch)
    return Sheet(world, sid(world), "sam")


@pytest.mark.parametrize("decision, marks", [({"action": "MODIFY", "final_marks": 3, "comment": "By hand"}, 3),
                                             ({"action": "REJECT", "comment": "Not an answer"}, 0)], ids=["marks", "rejected"])
def test_an_answer_the_ai_did_not_score_is_marked_and_published_out_of_its_rubric(without_scores, decision, marks):
    s = without_scores
    assert (s.answer()["ai_marks"], s.answer()["max_marks"]) == (None, 4)
    assert s.review(action="MODIFY", final_marks=4.5, comment="x").status_code == 422
    r = s.review(**decision)
    assert r.status_code == 200, r.text
    assert s.review("Q1b", action="MODIFY", final_marks=1, comment="Half of it").status_code == 200
    assert (s.view()["result"]["final_total"], s.view()["result"]["max_total"]) == (marks + 1, 6)
    assert s.publish().status_code == 200
    assert s.student_reads() == ((marks + 1, 6), {"Q1a": (marks, 4), "Q1b": (1, 2)})


def test_marks_a_person_gave_before_a_failed_evaluation_still_count(world, monkeypatch):
    unstate(world)
    s = Sheet(world, sid(world), "sam")
    assert s.review(action="MODIFY", final_marks=3, comment="By hand").status_code == 200
    fail_the_evaluation(world, monkeypatch)
    r = s.answer()
    assert (r["reviewed"], r["final_marks"], r["max_marks"], r["review_outdated"]) == (True, 3, 4, None)
    assert r["reviews"][0]["max_marks"] == 4  # recorded like a stated one
    assert s.review("Q1b", action="MODIFY", final_marks=2, comment="Complete").status_code == 200
    assert s.publish().status_code == 200 and s.student_reads() == ((5, 6), {"Q1a": (3, 4), "Q1b": (2, 2)})


def test_a_result_published_without_that_maximum_is_listed_and_never_changed(without_scores, capsys):
    """As an earlier version published it: Q1a rejected, 0 out of 0, and 1 out of 2 in total."""
    s = without_scores
    assert s.review(action="REJECT", comment="Not an answer").status_code == 200
    assert s.review("Q1b", action="MODIFY", final_marks=1, comment="Half of it").status_code == 200
    assert s.publish().status_code == 200
    with new_session() as db:
        db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(s.id)).one().max_total = 2
        db.query(m.HumanReview).filter_by(response_id=uuid.UUID(s.answer()["id"])).one().max_marks = None
        db.commit()
    before = everything()
    assert s.student_reads() == ((1, 2), {"Q1a": (0, 0), "Q1b": (1, 2)})
    assert cli.main(["check-marks"]) == 0
    out = capsys.readouterr().out
    assert f"{s.id} (published)" in out and "1 out of 2" in out and "1 out of 6" in out
    assert everything() == before


def test_another_rubric_total_needs_a_reason_once_a_person_has_marked_out_of_it(without_scores):
    """The rubric is this question's maximum, so replacing it would turn 3 of 4 into 3 of 5 without saying so."""
    s, w = without_scores, without_scores.w
    assert s.review(action="MODIFY", final_marks=3, comment="By hand").status_code == 200
    with new_session() as db:  # a rubric the AI has used is protected already: as if it never had been
        db.query(m.CriterionScore).delete()
        db.query(m.Evidence).delete()
        db.commit()
    before = everything()
    five = [{"description": "Names all three messages", "max_marks": 5}]
    refused = edit(w, criteria=five)
    assert refused.status_code == 409 and "maximum marks of Q1a" in refused.json()["detail"], refused.text
    assert everything() == before
    four = [{"description": "Names all three messages", "max_marks": 4}]
    assert edit(w, criteria=four).status_code == 200 and s.answer()["final_marks"] == 3
    assert edit(w, max_marks=4, marks_reason="As the rubric says").status_code == 200 and s.answer()["final_marks"] == 3
    assert audits("subquestion.max_marks_changed")[0]["answers_to_review_again"] == 0  # stated now, and not another one
    assert edit(w, criteria=five).status_code == 200  # now the question states its maximum: the rubric does not change it
    assert (s.answer()["final_marks"], s.answer()["max_marks"]) == (3, 4)


@pytest.fixture()
def no_maximum(world):
    """Q1a states no maximum and has no rubric, and its answer on a new sheet was never evaluated."""
    unstate(world)
    with new_session() as db:
        db.query(m.CriterionScore).delete()
        db.query(m.Evidence).delete()
        db.delete(db.get(m.SubQuestion, uuid.UUID(item(world)["id"])).rubric)
        db.commit()
    s = Sheet(world, new_sheet(world, "R002", 44), "sue")
    assert s.review("Q1b", action="MODIFY", final_marks=1, comment="Half of it").status_code == 200
    return s


def write_a_rubric(w):
    assert edit(w, criteria=[{"description": "Names all three messages", "max_marks": 4}]).status_code == 200
    approve(w)


@pytest.mark.parametrize("decision", [{"action": "MODIFY", "final_marks": 0}, {"action": "REJECT"}], ids=["marks", "rejected"])
def test_nobody_can_mark_an_answer_out_of_nothing(no_maximum, decision):
    """Not even 0: the question would count 0 of 0, and the paper would look as if it had never been in it."""
    s, before = no_maximum, everything()
    refused = s.review(comment="x", **decision)
    assert refused.status_code == 422 and "Q1a has no maximum marks" in refused.json()["detail"], refused.text
    assert everything() == before and s.publish().status_code == 422
    write_a_rubric(s.w)
    assert s.review(comment="x", **decision).status_code == 200
    assert s.publish().status_code == 200 and s.student_reads() == ((1, 6), {"Q1a": (0, 4), "Q1b": (1, 2)})


def test_an_answer_marked_out_of_nothing_by_an_earlier_version_is_not_published(no_maximum):
    s = no_maximum
    with new_session() as db:
        db.add(m.HumanReview(response_id=uuid.UUID(s.answer()["id"]), reviewer="Alice", action="REJECT", final_marks=0.0, comment="x"))
        db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(s.id)).one().status = "FINAL"
        db.commit()
    refused = s.publish()
    assert refused.status_code == 409 and "Q1a has no maximum marks" in refused.json()["detail"], refused.text
    assert s.student.get("/students/me/results").json() == []
    write_a_rubric(s.w)
    assert s.publish().status_code == 200 and s.student_reads()[0] == (1, 6)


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
