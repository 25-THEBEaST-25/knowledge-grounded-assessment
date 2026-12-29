"""The marks a student gets always fit the question they were given for.

The bug: lowering a question's maximum marks after its answers were marked left the old review in force. Publishing
then showed "4 out of 3" for the question and "6 out of 6" for the paper.

The rule: a review counts only for the maximum it was given out of. Changing the maximum of a marked question needs the
owner and a reason, is refused while a result with it is published, and sends its answers back for review. The earlier
review stays in the history; no mark is converted, lowered or removed.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with Q1a (4 marks) and Q1b (2 marks). Races that need row locks are in
test_evaluation_concurrency_postgres.py. Made-up people only."""
import uuid

import pytest
from sqlalchemy import update

from backend.app import cli
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import materials_service as mat, review_service
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (fixture)

REASON = "The printed paper says 3 marks for Q1a."


def aid(w):
    return w["X"]["id"]


def sid(w):
    return w["X"]["submission"]


def item(w, full_id="Q1a"):
    return next(x for x in w["alice"].get(f"/assessments/{aid(w)}").json()["items"] if x["full_id"] == full_id)


def edit(w, who="alice", full_id="Q1a", **body):
    return w[who].request("PATCH", f"/assessments/{aid(w)}/subquestions/{item(w, full_id)['id']}", json=body)


def approve(w):
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200


def lower(w, to=3, reason=REASON):
    r = edit(w, max_marks=to, marks_reason=reason)
    assert r.status_code == 200, r.text
    approve(w)


def view(w):
    return w["alice"].get(f"/submissions/{sid(w)}").json()


def answer(w, full_id="Q1a"):
    return next(r for r in view(w)["responses"] if r["subquestion"] == full_id)


def review(w, full_id="Q1a", who="alice", **body):
    return w[who].post(f"/responses/{answer(w, full_id)['id']}/review", json=body)


def publish(w):
    return w["alice"].post(f"/submissions/{sid(w)}/publish")


def unpublish(w):
    r = w["alice"].post(f"/submissions/{sid(w)}/unpublish", json={"reason": "Wrong maximum", "message": "Your result is being checked again."})
    assert r.status_code == 200, r.text


def student_result(w):
    return w["sam"].get("/students/me/results").json()


def reviews():
    with new_session() as db:
        return sorted((str(h.id), str(h.response_id), h.reviewer, h.action, h.ai_marks, h.final_marks, h.comment,
                       h.created_at.isoformat()) for h in db.query(m.HumanReview))


def audits(action):
    with new_session() as db:
        return [a.payload for a in db.query(m.AuditLog).filter_by(action=action).order_by(m.AuditLog.created_at)]


def everything():
    """All rows a refused change could have touched."""
    with new_session() as db:
        return {t.__tablename__: sorted(repr([(c.name, getattr(row, c.key)) for c in t.__table__.columns]) for row in db.query(t))
                for t in (m.Assessment, m.SubQuestion, m.Document, m.Submission, m.StudentResponse, m.CriterionScore,
                          m.HumanReview, m.AssessmentResult, m.AuditLog)}


@pytest.fixture()
def marked(world):
    """Both answers accepted: 4 of 4 and 2 of 2, not published."""
    accept_all(world["alice"], world["X"])
    return world


# ---------- the bug ----------
def test_a_lowered_maximum_never_publishes_more_marks_than_the_question_has(marked):
    lower(marked)
    r = publish(marked)
    assert r.status_code in (409, 422) and student_result(marked) == []

    assert review(marked, action="ACCEPT").status_code == 200  # the AI's 4 is limited to 3, and a person agrees
    assert publish(marked).status_code == 200
    [res] = student_result(marked)
    q = {x["subquestion"]: (x["final_marks"], x["max_marks"]) for x in res["questions"]}
    assert q == {"Q1a": (3, 3), "Q1b": (2, 2)}
    assert (res["final_total"], res["max_total"]) == (5, 5)


def test_the_answer_goes_back_to_review_and_the_page_is_told_why(marked):
    before = reviews()
    lower(marked)
    a, v = answer(marked), view(marked)
    assert a["reviewed"] is False and a["final_marks"] is None and a["max_marks"] == 3
    assert a["review_outdated"] == {"final_marks": 4, "max_marks": 4}
    assert item(marked)["marked"] is True  # the page then asks for a reason
    assert (v["status"], v["result"]["status"], v["result"]["final_total"]) == ("NEEDS_REVIEW", "UNDER_REVIEW", None)
    assert v["result"]["max_total"] == 5  # follows the question at once
    assert answer(marked, "Q1b")["reviewed"] is True  # only the changed question
    assert reviews() == before  # nothing converted, lowered or removed
    dash = marked["alice"].get(f"/assessments/{aid(marked)}/dashboard").json()
    assert {q: p["reviewed"] for q, p in dash["question_progress"].items()} == {"Q1a": 0, "Q1b": 1}
    assert [q["subquestion"] for q in dash["review_queue"]] == ["Q1a"]


def test_every_new_review_records_the_maximum_it_was_given_out_of(marked):
    assert {r["subquestion"]: r["reviews"][0]["max_marks"] for r in view(marked)["responses"]} == {"Q1a": 4, "Q1b": 2}


@pytest.mark.parametrize("status", ["PROCESSING", "EVALUATING", "FAILED"])
def test_a_sheet_that_is_being_read_or_evaluated_or_failed_keeps_its_status(marked, status):
    """Its own run ends that status; the change of a maximum must not release it."""
    with new_session() as db:
        db.get(m.Submission, uuid.UUID(sid(marked))).status = status
        db.commit()
    lower(marked)
    assert view(marked)["status"] == status and answer(marked)["reviewed"] is False


def test_publishing_shows_the_sums_of_the_questions_whatever_was_stored(marked):
    with new_session() as db:
        db.execute(update(m.AssessmentResult).where(m.AssessmentResult.submission_id == uuid.UUID(sid(marked)))
                   .values(max_total=9, final_total=8))
        db.commit()
    assert publish(marked).status_code == 200
    assert (student_result(marked)[0]["final_total"], student_result(marked)[0]["max_total"]) == (6, 6)


@pytest.mark.parametrize("new_max", [3, 6])
def test_a_mark_that_still_fits_must_be_confirmed_too(world, new_max):
    """2 of 4 is not the same judgement as 2 of 3 or 2 of 6: a person decides, SNAPTIX does not convert."""
    assert review(world, action="MODIFY", final_marks=2, comment="Half").status_code == 200
    assert review(world, "Q1b", action="ACCEPT").status_code == 200
    lower(world, to=new_max)
    assert answer(world)["reviewed"] is False
    assert publish(world).status_code in (409, 422)


def test_putting_the_old_maximum_back_makes_the_review_count_again(marked):
    lower(marked)
    lower(marked, to=4, reason="It was 4 after all.")
    a = answer(marked)
    assert a["reviewed"] is True and a["final_marks"] == 4 and a["review_outdated"] is None
    assert publish(marked).status_code == 200
    assert student_result(marked)[0]["final_total"] == 6


# ---------- permission and reason ----------
def test_a_reason_is_required_once_a_question_is_marked(marked):
    before = everything()
    for body in ({}, {"marks_reason": ""}, {"marks_reason": "  \n"}, {"marks_reason": "x" * 501}):
        assert edit(marked, max_marks=3, **body).status_code == 422
    assert everything() == before


def test_a_proposal_of_the_ai_counts_as_marked(world):
    """Not reviewed yet, but evaluated out of 4."""
    assert edit(world, max_marks=3).status_code == 422
    lower(world)
    a = answer(world)
    assert (a["ai_marks"], a["max_marks"], a["ai_marks_before_limit"]) == (3, 3, 4)  # shown, not silently cut
    assert answer(world, "Q1b")["ai_marks_before_limit"] is None


def test_an_unmarked_question_and_an_unchanged_value_need_no_reason(world):
    r = world["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "Computer Networks", "title": "New"})
    new = r.json()["id"]
    world["alice"].post(f"/assessments/{new}/documents", data={"kind": "question_paper"},
                        files={"file": ("q.txt", b"Q1(a) Explain TCP. [4 marks]\n")})
    sq = world["alice"].get(f"/assessments/{new}").json()["items"][0]["id"]
    assert world["alice"].request("PATCH", f"/assessments/{new}/subquestions/{sq}", json={"max_marks": 3}).status_code == 200
    assert edit(world, text="Explain the handshake.", max_marks=4).status_code == 200  # the page sends every field
    assert audits("subquestion.max_marks_changed") == []


@pytest.mark.parametrize("who, expected", [("gina", 403), ("pat", 403), ("admin", 404), ("bob", 404), ("sam", 403)])
def test_only_the_owner_changes_a_maximum(marked, who, expected):
    before = everything()
    assert edit(marked, who=who, max_marks=3, marks_reason=REASON).status_code in (expected, 403, 404)
    assert everything() == before


def test_the_audit_row_names_the_change_the_reason_and_the_answers(marked):
    lower(marked)
    assert audits("subquestion.max_marks_changed") == [
        {"subquestion": "Q1a", "from": 4, "to": 3, "reason": REASON, "answers_to_review_again": 1,
         "submissions": [sid(marked)]}]


# ---------- published results ----------
def test_the_maximum_of_a_published_question_cannot_change(marked):
    assert publish(marked).status_code == 200
    before, shown = everything(), student_result(marked)
    r = edit(marked, max_marks=3, marks_reason=REASON)
    assert r.status_code == 409 and "results are published" in r.json()["detail"]  # content_lock refuses it first
    assert "the maximum marks of Q1a cannot be changed" in r.json()["detail"]
    assert everything() == before and student_result(marked) == shown


def test_another_students_published_result_blocks_it_too(marked):
    r = marked["alice"].post(f"/assessments/{aid(marked)}/submissions", data={"roll_no": "R050", "student_name": "P"},
                             files={"file": ("s.png", png(40))})
    other = r.json()["submission_id"]
    for step in ("process", "confirm-ocr", "evaluate"):
        assert marked["alice"].post(f"/submissions/{other}/{step}", params={"sync": "true"}).status_code in (200, 202)
    assert publish(marked).status_code == 200
    assert edit(marked, max_marks=3, marks_reason=REASON).status_code == 409


def test_correct_a_published_maximum_by_unpublishing_reviewing_and_publishing_again(marked):
    assert publish(marked).status_code == 200
    unpublish(marked)
    lower(marked)
    assert student_result(marked) == [] and publish(marked).status_code in (409, 422)
    assert review(marked, action="MODIFY", final_marks=2.5, comment="Out of 3 now").status_code == 200
    assert publish(marked).status_code == 200
    assert (student_result(marked)[0]["final_total"], student_result(marked)[0]["max_total"]) == (4.5, 5)
    assert audits("result.republished") == [{"final_total": 4.5, "final_total_when_unpublished": 6}]


# ---------- the other ways a maximum can change ----------
def test_a_new_question_paper_cannot_change_the_maximum_of_a_marked_question(marked):
    before = everything()
    r = marked["alice"].post(f"/assessments/{aid(marked)}/documents", data={"kind": "question_paper"}, files={
        "file": ("q2.txt", b"Q1(b) State the purpose of the sliding window. [2 marks]\nQ1(a) Explain TCP. [3 marks]\n")})
    assert r.status_code == 409 and "Q1a" in r.json()["detail"] and "Q1b" not in r.json()["detail"]
    assert everything() == before


def test_a_new_question_paper_with_the_same_maximum_is_still_accepted(marked):
    r = marked["alice"].post(f"/assessments/{aid(marked)}/documents", data={"kind": "question_paper"}, files={
        "file": ("q2.txt", b"Q1(a) Explain the TCP handshake. [4 marks]\n")})
    assert r.status_code == 201 and answer(marked)["reviewed"] is True


# ---------- reviewing ----------
def test_marks_decided_on_a_page_that_shows_another_maximum_are_refused(world):
    """The reviewer's page still says "out of 4"; a 3 typed there would be recorded as full marks."""
    lower(world)
    before = reviews()
    r = review(world, action="MODIFY", final_marks=2, comment="Half", max_marks=4)
    assert r.status_code == 409 and "3" in r.json()["detail"] and reviews() == before
    assert review(world, action="MODIFY", final_marks=2, comment="Half", max_marks=3).status_code == 200


@pytest.mark.parametrize("marks", [3.5, 4, -1])
def test_marks_outside_the_new_maximum_are_refused(world, marks):
    lower(world)
    assert review(world, action="MODIFY", final_marks=marks, comment="c").status_code == 422


# ---------- records from before this check ----------
def _old_records(w, max_marks=3):
    """A review stored without its maximum, then a question changed by the earlier version."""
    with new_session() as db:
        db.execute(update(m.HumanReview).values(max_marks=None))
        db.execute(update(m.SubQuestion).where(m.SubQuestion.full_id == "Q1a", m.SubQuestion.id == uuid.UUID(item(w)["id"]))
                   .values(max_marks=max_marks))
        db.commit()


def test_an_old_impossible_mark_is_not_published(marked):
    _old_records(marked)
    before = everything()
    r = publish(marked)
    assert r.status_code == 409 and "Q1a" in r.json()["detail"]
    assert everything() == before


def test_an_old_review_that_fits_still_counts(marked):
    _old_records(marked, max_marks=4)
    assert answer(marked)["reviewed"] is True and publish(marked).status_code == 200


def test_changing_the_maximum_records_what_an_old_review_was_given_out_of(marked):
    _old_records(marked, max_marks=4)
    assert review(marked, action="MODIFY", final_marks=2, comment="Half").status_code == 200
    _old_records(marked, max_marks=4)
    lower(marked)
    assert answer(marked)["review_outdated"] == {"final_marks": 2, "max_marks": 4}


def test_an_old_published_result_is_reported_and_never_changed(marked, capsys):
    assert publish(marked).status_code == 200
    _old_records(marked)
    before, shown = everything(), student_result(marked)
    q = {x["subquestion"]: x["final_marks"] for x in shown[0]["questions"]}
    assert q["Q1a"] == 4  # what the student was told stays until a person unpublishes it
    a = answer(marked)
    assert a["review_outdated"]["final_marks"] == 4  # faculty see that it needs a correction

    assert cli.main(["check-marks"]) == 0
    out = capsys.readouterr().out
    assert "1 of 2 results" in out and f"{sid(marked)} (published)" in out and "Q1a (4 out of 3)" in out
    assert "R001" not in out and "Student" not in out  # no student details
    assert everything() == before and student_result(marked) == shown

    unpublish(marked)
    assert publish(marked).status_code == 409


def test_the_check_finds_nothing_in_sound_records(marked, capsys):
    assert publish(marked).status_code == 200
    before = everything()
    assert cli.main(["check-marks"]) == 0
    assert "0 of 2 results" in capsys.readouterr().out and everything() == before


def test_the_check_finds_a_published_total_that_differs_from_its_questions(marked, capsys):
    assert publish(marked).status_code == 200
    with new_session() as db:
        db.execute(update(m.AssessmentResult).where(m.AssessmentResult.submission_id == uuid.UUID(sid(marked)))
                   .values(max_total=9))
        db.commit()
    assert cli.main(["check-marks"]) == 0
    assert "6 out of 9" in capsys.readouterr().out


# ---------- interruption ----------
def test_a_failure_during_the_change_leaves_everything_as_it_was(marked, monkeypatch):
    before = everything()

    def broken(*a, **kw):
        raise RuntimeError("connection lost")
    monkeypatch.setattr(review_service, "recompute_submission_result", broken)
    with new_session() as db:
        sq = db.get(m.SubQuestion, uuid.UUID(item(marked)["id"]))
        with pytest.raises(RuntimeError):
            mat.edit_subquestion(db, sq, text=None, max_marks=3, model_answer=None, criteria=None, actor="Alice",
                                 marks_reason=REASON)
        db.rollback()
    assert everything() == before
