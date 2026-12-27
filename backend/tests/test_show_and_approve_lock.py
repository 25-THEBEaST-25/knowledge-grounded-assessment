"""Showing the questions and approving them: who may, in which state, what each locks, and what happens when one runs
at the same moment as an edit or a publication. The races run on SQLite (write lock) and PostgreSQL (row lock)."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import materials_service, review_service, student_portal
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import MODEL_ANSWERS, QUESTION_PAPER, RUBRIC
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import (
    NEW_PAPER, aid, edit, faculty_upload, graded, items, locked, publish_result, show_questions, stored, student_view,
    upload, without_sheets,
)
from backend.tests.test_student_portal import access


def approve(w, who="alice"):
    return w[who].post(f"/assessments/{aid(w)}/approve")


def status(w):
    return w["alice"].get(f"/assessments/{aid(w)}").json()["status"]


def _unpublished(w):
    return without_sheets(w)


def _shown(w):
    w = without_sheets(w)
    show_questions(w)
    return w


def _paper_sheet(w):
    return w  # X: a sheet faculty uploaded, questions never shown


def _answered(w):
    show_questions(w)
    return w


def _answered_then_hidden(w):
    show_questions(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    return w


def _published(w):
    publish_result(w)
    return w


STATES = {"unpublished": (_unpublished, False), "shown": (_shown, True), "paper sheet": (_paper_sheet, False),
          "answered": (_answered, True), "answered then hidden": (_answered_then_hidden, True),
          "result published": (_published, True)}


@pytest.fixture(params=STATES)
def state(world, request):
    """(the world with X in this state, whether its questions are locked)"""
    make, is_locked = STATES[request.param]
    return make(world), is_locked


# ---------- who, in every state ----------
def test_only_the_owner_shows_or_approves(state):
    w, _ = state
    before, seen = stored(w), student_view(w)
    member = aid(w) == w["X"]["id"] and w["gina"].get(f"/assessments/{aid(w)}").status_code == 200
    for who, may_not in (("gina", 403 if member else 404), ("pat", 403 if member else 404), ("bob", 404), ("sam", 403)):
        for shown in (True, False):
            assert access(w[who], aid(w), questions_visible=shown).status_code == may_not, who
        assert approve(w, who).status_code == may_not, who
    assert access(w["admin"], aid(w), questions_visible=True).status_code == 403
    assert approve(w, "admin").status_code == 404
    assert stored(w) == before and student_view(w) == seen


def test_showing_locks_and_changes_no_content(state):
    w, _ = state
    content = {k: v for k, v in stored(w).items() if k not in ("assessment", "audit")}
    show_questions(w)
    assert {k: v for k, v in stored(w).items() if k not in ("assessment", "audit")} == content
    assert [q["text"] for q in student_view(w)["questions"]] == [i["text"] for i in items(w)]
    locked(edit(w, text="After showing?"))
    locked(upload(w, "question_paper", NEW_PAPER))
    locked(access(w["alice"], aid(w), instructions="Answer any one."))


def test_approving_neither_lifts_nor_sets_the_lock_by_itself(state):
    w, is_locked = state
    marks, seen = graded(), student_view(w)
    assert approve(w).status_code == 200
    assert graded() == marks and student_view(w) == seen
    r = edit(w, text="After approving?")
    if is_locked:
        locked(r)
    else:
        assert r.status_code == 200


# ---------- what a student sees after a correction ----------
def test_a_correction_reaches_students_only_once_approved(world):
    w = _shown(world)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert edit(w, text="Corrected?").status_code == 200
    show_questions(w)
    assert student_view(w)["questions"] == []  # shown, but not approved
    locked(edit(w, text="Corrected again?"))
    assert approve(w).status_code == 200
    assert student_view(w)["questions"][0]["text"] == "Corrected?"


def test_the_first_approval_shows_and_locks_when_the_setting_is_on(world):
    w = world
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "First"}).json()["id"]
    w = {**w, "X": {**w["X"], "id": a}}
    show_questions(w)
    assert approve(w).status_code == 422  # nothing to approve; nothing locked either
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS), ("rubric", RUBRIC)):
        assert upload(w, kind, content).status_code == 201
    assert edit(w, text="Still a draft").status_code == 200
    assert approve(w).status_code == 200
    locked(edit(w, text="Now shown?"))


# ---------- races ----------
def _while_open(db, request):
    """Start `request` while this uncommitted transaction holds the assessment: it must wait. Its response after commit."""
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(request)
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        return pending.result(timeout=20)


def _assessment(db, w):
    return db.get(m.Assessment, uuid.UUID(aid(w)))


def _edit_in(db, w, text):
    sq = db.get(m.SubQuestion, uuid.UUID(items(w)[0]["id"]))
    assert materials_service.edit_subquestion(db, sq, text=text, max_marks=None, model_answer=None, criteria=None,
                                              actor="Alice")
    db.flush()


def test_instructions_cannot_change_while_a_result_is_being_published(world):
    w = world
    for rid in w["X"]["responses"]:
        assert w["alice"].post(f"/responses/{rid}/review", json={"action": "ACCEPT"}).status_code == 200
    with new_session() as db:
        review_service.publish_result(db, uuid.UUID(w["X"]["submission"]), reviewer="Alice")
        db.flush()
        locked(_while_open(db, lambda: access(w["alice"], aid(w), instructions="Slipped in")))
    assert student_view(w)["instructions"] == ""


def test_an_edit_waits_for_the_questions_being_shown(world):
    w = _unpublished(world)
    sq = items(w)[0]["id"]
    with new_session() as db:
        student_portal.update_access(db, _assessment(db, w), "Alice", {"questions_visible": True})
        r = _while_open(db, lambda: w["alice"].request("PATCH", f"/assessments/{aid(w)}/subquestions/{sq}",
                                                       json={"text": "Slipped in"}))
    locked(r)


def test_showing_waits_for_an_edit_and_shows_nothing_unapproved(world):
    w = _unpublished(world)
    with new_session() as db:
        _edit_in(db, w, "Edited first")
        r = _while_open(db, lambda: access(w["alice"], aid(w), questions_visible=True))
    assert r.status_code == 200
    assert student_view(w)["questions"] == []
    assert approve(w).status_code == 200
    assert student_view(w)["questions"][0]["text"] == "Edited first"


def test_an_approval_waits_for_an_edit_and_really_approves(world):
    """The approval had read the assessment as approved before it waited; the edit then returned it to DRAFT."""
    w = _unpublished(world)
    with new_session() as db:
        _edit_in(db, w, "Edited first")
        r = _while_open(db, lambda: approve(w))
    assert r.status_code == 200
    assert status(w) == "MATERIALS_APPROVED"
    assert [(i["text"], i["approved"]) for i in items(w)][0] == ("Edited first", True)


def test_an_edit_waits_for_the_approval_that_shows_the_questions(world):
    w = world
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "First"}).json()["id"]
    w = {**w, "X": {**w["X"], "id": a}}
    show_questions(w)
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS)):
        assert upload(w, kind, content).status_code == 201
    sq = items(w)[0]["id"]
    with new_session() as db:
        materials_service.approve_assessment(db, _assessment(db, w), "Alice")
        r = _while_open(db, lambda: w["alice"].request("PATCH", f"/assessments/{a}/subquestions/{sq}",
                                                       json={"text": "Slipped in"}))
    locked(r)


def test_a_question_paper_is_refused_if_the_questions_were_shown_while_it_was_read(world, monkeypatch):
    """Reading a scanned paper takes long, so it happens before the row is taken; the lock is checked again after."""
    w = _unpublished(world)
    read = materials_service.extract_material_text

    def slow_read(filename, content):
        show_questions(w)
        return read(filename, content)
    monkeypatch.setattr(materials_service, "extract_material_text", slow_read)
    locked(upload(w, "question_paper", NEW_PAPER))
    assert "TCP" in student_view(w)["questions"][0]["text"]


def test_faculty_sheets_make_shown_questions_permanent(world):
    w = _shown(world)
    assert faculty_upload(w).status_code == 201
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert approve(w).status_code == 200
    locked(edit(w, text="Different?"))
