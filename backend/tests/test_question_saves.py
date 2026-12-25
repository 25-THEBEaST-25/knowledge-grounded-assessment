"""Saving a question: an unchanged save changes and records nothing; a real edit is recorded in full and needs approval.

Uses the world of test_assessment_access (Alice owns X, Sam is its student). SQLite, and PostgreSQL when configured."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import QUESTION_PAPER, RUBRIC
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import (
    aid, edit, graded, items, publish_result, show_questions, stored, student_view, upload, without_sheets,
)

CRITERIA = [("C1", "Client sends SYN", 1.0, False), ("C2", "Server replies SYN-ACK", 2.0, True),
            ("C3", "Client sends ACK", 1.0, False)]


def crits(rows):
    return [dict(zip(("code", "description", "max_marks", "partial_credit"), r)) for r in rows]


def status(w):
    return w["alice"].get(f"/assessments/{aid(w)}").json()["status"]


def audit(w, action):
    """As the owner reads it, newest first."""
    return [r for r in w["alice"].get(f"/assessments/{aid(w)}/audit").json() if r["action"] == action]


def as_the_page_sends(item, **changed):
    """Every field, on every save; an absent model answer is an empty field (ItemFields in the assessment page)."""
    body = {"text": item["text"], "max_marks": item["max_marks"], "model_answer": item["model_answer"] or "",
            "criteria": [{k: c[k] for k in ("code", "description", "max_marks", "partial_credit")}
                         for c in item["rubric"] or []]}
    return {**body, **changed}


@pytest.fixture(params=["graded", "shown with uploads open", "result published"])
def approved(world, request):
    if request.param == "shown with uploads open":
        show_questions(world, student_uploads_open=True)
    if request.param == "result published":
        publish_result(world)
    return world


# ---------- unchanged ----------
def test_an_unchanged_save_changes_and_records_nothing(approved):
    w = approved
    before, seen = stored(w), student_view(w)  # includes status, approvals, versions, marks and the number of audit rows
    portal = w["sam"].get(f"/students/me/assessments/{aid(w)}").json()
    q = items(w)[0]
    for body in (as_the_page_sends(q), {}, {"text": q["text"]}, {"max_marks": 4}, {"model_answer": q["model_answer"]},
                 {"criteria": [{k: v for k, v in c.items() if k != "code"} for c in crits(CRITERIA)]}):  # codes default
        r = edit(w, **body)
        assert r.status_code == 200 and r.json() == {"ok": True, "changed": False}, (body, r.text)
        assert stored(w) == before, body
    assert status(w) == "MATERIALS_APPROVED"
    assert student_view(w) == seen
    assert w["sam"].get(f"/students/me/assessments/{aid(w)}").json() == portal  # uploads stay open


def test_an_unchanged_save_of_a_question_without_an_answer_adds_none(world):
    """The page sends "" for a missing model answer; stored as an answer, it would let the question be approved."""
    w = world
    with new_session() as db:
        q = m.Question(assessment_id=uuid.UUID(aid(w)), qid="Q2")
        q.subquestions = [m.SubQuestion(key="", full_id="Q2", text="No answer yet", max_marks=5)]
        db.add(q)
        db.commit()
    q2 = next(i for i in items(w) if i["full_id"] == "Q2")
    assert edit(w, item="Q2", **as_the_page_sends(q2)).json()["changed"] is False
    after = next(i for i in items(w) if i["full_id"] == "Q2")
    assert after == q2 and "MODEL_ANSWER_MISSING" in after["issues"]
    assert audit(w, "subquestion.edited") == []


def test_an_invalid_save_is_still_refused(world):
    assert edit(world, max_marks=0).status_code == 422
    assert edit(world, criteria=[{"description": "Same code", "max_marks": 1, "code": "C1"},
                                 {"description": "Same code", "max_marks": 1, "code": "C1"}]).status_code in (409, 422)


# ---------- genuine ----------
@pytest.mark.parametrize("change, recorded", [
    ({"text": "Explain UDP."}, {"text": {"from": "Explain the TCP three-way handshake. [4 marks]", "to": "Explain UDP."}}),
    ({"text": "Explain the TCP three-way handshake. [4 marks] "},  # one space is a change
     {"text": {"from": "Explain the TCP three-way handshake. [4 marks]",
               "to": "Explain the TCP three-way handshake. [4 marks] "}}),
    ({"max_marks": 4.5}, {"max_marks": {"from": 4.0, "to": 4.5}}),
    ({"criteria": crits(CRITERIA[:2])}, {"criteria": {"from": crits(CRITERIA), "to": crits(CRITERIA[:2])}}),
    ({"criteria": crits([CRITERIA[0], (*CRITERIA[1][:3], False), CRITERIA[2]])},
     {"criteria": {"from": crits(CRITERIA), "to": crits([CRITERIA[0], (*CRITERIA[1][:3], False), CRITERIA[2]])}}),
])
def test_a_genuine_edit_is_recorded_in_full_and_needs_approval(world, change, recorded):
    w = without_sheets(world)
    q = items(w)[0]
    r = edit(w, **as_the_page_sends(q, **change))
    assert r.status_code == 200 and r.json()["changed"] is True, r.text
    [row] = audit(w, "subquestion.edited")
    assert row["payload"] == {"full_id": "Q1a", "changes": recorded}  # only what changed, not every field sent
    assert row["entity_id"] == q["id"] and row["actor"] == "Alice" and row["actor_user_id"] == str(w["ids"]["alice"])
    after = items(w)[0]
    assert {k: after["rubric" if k == "criteria" else k] for k in recorded} == {k: v["to"] for k, v in recorded.items()}
    assert status(w) == "DRAFT" and after["approved"] is False and items(w)[1]["approved"] is True
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200
    assert status(w) == "MATERIALS_APPROVED"


def test_a_model_answer_edit_from_the_page_works_after_grading(world):
    """The page sends the unchanged rubric along; graded answers use it, and it was refused as a replacement."""
    w = world
    marks, q = graded(), items(w)[0]
    assert edit(w, **as_the_page_sends(q, model_answer="Better.")).json() == {"ok": True, "changed": True}
    [row] = audit(w, "subquestion.edited")
    assert row["payload"]["changes"] == {"model_answer": {"from": q["model_answer"], "to": "Better."}}
    assert graded() == marks and items(w)[0]["rubric"] == q["rubric"]


def test_an_edit_and_its_reversal_are_both_recorded(world):
    w = world
    original = items(w)[0]["text"]
    for text in ("Second", "Second", original):  # the repeated save is not an edit
        assert edit(w, text=text).status_code == 200
    assert [r["payload"]["changes"]["text"] for r in audit(w, "subquestion.edited")] == [
        {"from": "Second", "to": original}, {"from": original, "to": "Second"}]


def test_an_upload_records_the_content_it_replaced(world):
    w = without_sheets(world)
    n = len(audit(w, "document.uploaded"))
    assert upload(w, "question_paper", QUESTION_PAPER).json()["duplicate"] is True
    assert status(w) == "MATERIALS_APPROVED" and len(audit(w, "document.uploaded")) == n  # the same file: nothing
    new = QUESTION_PAPER.replace(b"sliding window. [2 marks]", b"congestion window. [3 marks]")
    assert upload(w, "question_paper", new).status_code == 201
    assert audit(w, "document.uploaded")[0]["payload"] == {
        "kind": "question_paper", "filename": "new.txt", "items": 2, "changes": {"Q1b": {
            "text": {"from": "State the purpose of the sliding window. [2 marks]",
                     "to": "State the purpose of the congestion window. [3 marks]"},
            "max_marks": {"from": 2.0, "to": 3.0}}}}
    assert status(w) == "DRAFT"
    assert upload(w, "rubric", RUBRIC.replace(b"Explains flow control", b"Names flow control")).status_code == 201
    changes = audit(w, "document.uploaded")[0]["payload"]["changes"]
    assert list(changes) == ["Q1b"] and changes["Q1b"]["criteria"]["to"][0]["description"] == "Names flow control"
