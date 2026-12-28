"""A model answer without a single visible character is no model answer: it cannot be saved, approved or used for marks.

The bug: an empty, blank or invisible text was saved and approved like any other, and the AI then marked students against
nothing. Marks that already exist are never changed; the review page warns instead.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with Q1a (4 marks) and Q1b (2 marks). Made-up people only."""
import uuid

import pytest
from sqlalchemy import update

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import text_evaluator
from backend.app.services.visible_text import has_visible_text
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import fake_llm_factory, png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (fixture)

EMPTY = {"empty": "", "spaces": "  \n\t ", "no-break space": "\u00a0\u2003", "zero width": "\u200b\u200d\ufeff",
         "direction marks": "\u200e\u202e", "soft hyphen": "\u00ad", "braille blank": "\u2800", "hangul filler": "\u3164\uffa0",
         "variation selector": "\ufe0f\u034f"}
empties = pytest.mark.parametrize("empty", EMPTY.values(), ids=EMPTY.keys())


def aid(w):
    return w["X"]["id"]


def sid(w):
    return w["X"]["submission"]


def item(w, full_id="Q1a"):
    return next(x for x in w["alice"].get(f"/assessments/{aid(w)}").json()["items"] if x["full_id"] == full_id)


def edit(w, full_id="Q1a", **body):
    return w["alice"].request("PATCH", f"/assessments/{aid(w)}/subquestions/{item(w, full_id)['id']}", json=body)


def approve(w):
    return w["alice"].post(f"/assessments/{aid(w)}/approve")


def upload(w, text, kind="model_answer"):
    return w["alice"].post(f"/assessments/{aid(w)}/documents", data={"kind": kind},
                           files={"file": ("a.txt", text.encode())})


def view(w, submission=None):
    return w["alice"].get(f"/submissions/{submission or sid(w)}").json()


def answer(w, full_id="Q1a", submission=None):
    return next(r for r in view(w, submission)["responses"] if r["subquestion"] == full_id)


def publish(w):
    return w["alice"].post(f"/submissions/{sid(w)}/publish")


def everything():
    with new_session() as db:
        return {t.__tablename__: sorted(repr([(c.name, getattr(row, c.key)) for c in t.__table__.columns]) for row in db.query(t))
                for t in (m.Assessment, m.SubQuestion, m.ModelAnswer, m.StudentResponse, m.CriterionScore, m.HumanReview,
                          m.AssessmentResult, m.AuditLog)}


def store_empty(w, full_id="Q1a", text=" \u200b"):
    """As an earlier version left it: empty, and approved."""
    with new_session() as db:
        db.execute(update(m.ModelAnswer).where(m.ModelAnswer.subquestion_id == uuid.UUID(item(w, full_id)["id"])).values(text=text))
        db.commit()


@empties
def test_text_that_nobody_can_see_is_not_text(empty):
    assert not has_visible_text(empty) and has_visible_text(empty + "x")


@pytest.mark.parametrize("text", ["0", "=", "?", "\u2192", "\u0915\u094d", "\U0001f600", "\u4e2d", "e\u0301", "\\frac"])
def test_every_visible_answer_counts(text):
    assert has_visible_text(text)


def test_nothing_is_not_text():
    assert not has_visible_text(None)


# ---------- saving ----------
@empties
def test_a_model_answer_cannot_be_emptied(world, empty):
    before = everything()
    r = edit(world, text="Changed too", model_answer=empty)
    assert r.status_code == 422 and "Q1a" in r.json()["detail"]
    assert everything() == before  # the whole edit is refused; the question stays approved


def test_a_question_without_a_model_answer_can_still_be_edited(world):
    """The page sends an empty field when there is none yet: that is not a model answer."""
    assert upload(world, "Q2 Name the port of HTTPS. [1 mark]\n", kind="question_paper").status_code == 201
    assert edit(world, "Q2", text="Name the HTTPS port.", model_answer="").status_code == 200
    q2 = item(world, "Q2")
    assert q2["text"] == "Name the HTTPS port." and q2["model_answer"] is None and "MODEL_ANSWER_MISSING" in q2["issues"]


def test_an_uploaded_answer_nobody_can_see_is_skipped_and_the_earlier_one_kept(world):
    before = {q: item(world, q)["model_answer"] for q in ("Q1a", "Q1b")}
    r = upload(world, "Q1(a) \u200b\u200b\nQ1(b) Flow control, by the receiver.\n")
    assert r.status_code == 201 and r.json()["items"] == 1
    assert item(world, "Q1a")["model_answer"] == before["Q1a"]
    assert item(world, "Q1b")["model_answer"] == "Flow control, by the receiver."


# ---------- approving ----------
def test_an_empty_one_from_before_stops_the_approval_and_is_named(world):
    store_empty(world)
    assert edit(world, "Q1b", text="State the purpose of the window.").status_code == 200
    before = everything()
    r = approve(world)
    assert r.status_code == 422 and "Q1a" in r.json()["detail"] and "Q1b" not in r.json()["detail"]
    assert everything() == before
    assert "MODEL_ANSWER_EMPTY" in item(world)["issues"] and item(world, "Q1b")["issues"] == []

    assert edit(world, model_answer="SYN, SYN-ACK, ACK.").status_code == 200
    assert approve(world).status_code == 200


# ---------- marking ----------
def new_sheet(w):
    r = w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": "R070", "student_name": "P"},
                        files={"file": ("s.png", png(44))})
    other = r.json()["submission_id"]
    assert w["alice"].post(f"/submissions/{other}/process", params={"sync": "true"}).status_code == 202
    assert w["alice"].post(f"/submissions/{other}/confirm-ocr").status_code == 200
    return other


def test_the_ai_never_marks_against_an_empty_model_answer(world, monkeypatch):
    store_empty(world)
    prompts = []
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory(calls=prompts))
    other = new_sheet(world)
    assert world["alice"].post(f"/submissions/{other}/evaluate", params={"sync": "true"}).status_code == 202
    a = answer(world, "Q1a", other)
    assert a["ai_marks"] is None and a["plan"]["status"] == "FAILED" and "MODEL_ANSWER_EMPTY" in a["review_reasons"]
    assert answer(world, "Q1b", other)["ai_marks"] == 2 and len(prompts) == 2 and prompts[0] == prompts[1]  # only Q1b reached the AI, read twice


def test_marks_from_before_are_kept_but_cannot_be_accepted_or_published(world):
    store_empty(world)
    before = everything()
    a = answer(world)
    assert a["ai_marks"] == 4 and a["model_answer_empty"] is True and answer(world, "Q1b")["model_answer_empty"] is False
    r = world["alice"].post(f"/responses/{a['id']}/review", json={"action": "ACCEPT"})
    assert r.status_code == 422 and "model answer" in r.json()["detail"]
    assert everything() == before


def test_a_result_is_not_published_while_a_model_answer_is_empty(world):
    accept_all(world["alice"], world["X"])
    store_empty(world)
    before = everything()
    r = publish(world)
    assert r.status_code == 409 and "Q1a" in r.json()["detail"]
    assert everything() == before

    assert edit(world, model_answer="SYN, SYN-ACK, ACK.").status_code == 200
    assert approve(world).status_code == 200
    r = publish(world)
    assert r.status_code == 409 and "Q1a (model answer)" in r.json()["detail"]  # the marks were for the earlier one
    decided = world["alice"].post(f"/responses/{world['X']['responses'][0]}/review",
                                  json={"action": "MODIFY", "final_marks": 4, "comment": "Checked again: the same marks"})
    assert decided.status_code == 200
    assert publish(world).status_code == 200


def test_a_published_result_is_never_changed(world):
    accept_all(world["alice"], world["X"])
    assert publish(world).status_code == 200
    shown = world["sam"].get("/students/me/results").json()
    store_empty(world)
    assert world["sam"].get("/students/me/results").json() == shown
    assert publish(world).status_code == 200  # already published: nothing to do
