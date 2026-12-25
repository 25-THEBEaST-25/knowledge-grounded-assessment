"""A student's answer sheet is accepted only for the questions the student was shown.

The assignment names its questions' version; the upload sends it back. Faculty may still correct shown questions while
nobody has submitted, so a student can hold an older version. The races run on SQLite and PostgreSQL."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import materials_service, student_portal
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import aid, edit, graded, items, locked, show_questions, without_sheets
from backend.tests.test_student_portal import access


def opened(w, who="sam") -> dict:
    """The page the student has open."""
    r = w[who].get(f"/students/me/assessments/{aid(w)}")
    assert r.status_code == 200, r.text
    return r.json()


def submit(w, version, who="sam", seed=70):
    data = {} if version is None else {"questions_version": version}
    return w[who].post(f"/students/me/assessments/{aid(w)}/submissions", data=data,
                       files={"file": ("mine.png", png(seed))})


def hide(w, **extra):
    assert access(w["alice"], aid(w), questions_visible=False, **extra).status_code == 200


def approve(w):
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200


def sheets(w):
    with new_session() as db:
        return db.query(m.Submission).filter_by(assessment_id=uuid.UUID(aid(w))).count()


def stale(r, words="changed since you opened"):
    assert r.status_code == 409 and words in r.json()["detail"], (r.status_code, r.text)


@pytest.fixture()
def open_(world):
    """Shown, with uploads open, and not answered yet."""
    w = without_sheets(world)
    show_questions(w, student_uploads_open=True)
    return w


def test_a_sheet_for_an_older_version_is_refused(open_):
    w = open_
    page, marks = opened(w), graded()
    hide(w)
    assert edit(w, text="A corrected question").status_code == 200
    approve(w)
    show_questions(w)
    stale(submit(w, page["questions_version"]))
    stale(submit(w, None))   # a client that does not say what it saw
    stale(submit(w, "made up"))
    assert sheets(w) == 0 and graded() == marks  # nothing stored, and the one upload is not used up

    page = opened(w)
    assert page["questions"][0]["text"] == "A corrected question" and page["can_upload"] is True
    assert submit(w, page["questions_version"]).status_code == 201
    locked(edit(w, text="And again?"))


@pytest.mark.parametrize("change", [{"max_marks": 9}, {"text": "Explain the TCP three-way handshake.  [4 marks]"}])
def test_every_visible_change_is_a_new_version(open_, change):
    w = open_
    before = opened(w)["questions_version"]
    hide(w)
    assert edit(w, **change).json()["changed"] is True
    approve(w)
    show_questions(w)
    assert opened(w)["questions_version"] != before
    stale(submit(w, before))


def test_what_students_do_not_see_does_not_invalidate_their_page(open_):
    """Model answers and rubrics, an unchanged save, a new approval, and hiding and showing the same questions."""
    w = open_
    version = opened(w)["questions_version"]
    assert edit(w, text=items(w)[0]["text"]).json()["changed"] is False
    assert edit(w, model_answer="Better.", criteria=[{"description": "Another criterion", "max_marks": 4}]
                ).status_code == 200
    hide(w)
    approve(w)
    show_questions(w)
    assert opened(w)["questions_version"] == version
    assert submit(w, version).status_code == 201


def test_hiding_unchanged_questions_does_not_refuse_the_answers(open_):
    """Faculty hide the questions when the exam ends and leave uploads open for the scans."""
    w = open_
    version = opened(w)["questions_version"]
    hide(w)
    after = opened(w)
    assert after["questions"] == [] and after["questions_version"] is None  # says nothing about hidden questions
    assert submit(w, version).status_code == 201


def test_a_page_opened_after_hiding_may_submit_while_the_questions_are_unchanged(open_):
    w = open_
    hide(w)
    assert submit(w, None).status_code == 201


def test_reloading_does_not_get_an_old_answer_past_hidden_corrected_questions(open_):
    w = open_
    version = opened(w)["questions_version"]
    hide(w)
    assert edit(w, text="A corrected question").status_code == 200
    approve(w)
    for sent in (version, opened(w)["questions_version"]):  # the old page, then the reloaded one
        stale(submit(w, sent), "not shown yet")
    assert sheets(w) == 0
    show_questions(w)
    assert submit(w, opened(w)["questions_version"]).status_code == 201


def test_only_what_was_really_visible_counts_as_seen(open_):
    """Corrected, "shown" while not approved (students see nothing), hidden again: nobody saw the correction."""
    w = open_
    hide(w)
    assert edit(w, text="A corrected question").status_code == 200
    show_questions(w)
    assert opened(w)["questions"] == []
    hide(w)
    approve(w)
    stale(submit(w, None), "not shown yet")


def test_questions_shown_by_an_approval_count_as_seen(world):
    """The setting was already on, so the approval showed them; a model answer then waits for approval as they are
    hidden. Neither makes students' answers to them current after a correction."""
    w = without_sheets(world)
    assert edit(w, text="First wording").status_code == 200
    show_questions(w, student_uploads_open=True)
    approve(w)
    assert opened(w)["questions"][0]["text"] == "First wording"
    assert edit(w, model_answer="Better.").status_code == 200
    hide(w)
    assert edit(w, text="Second wording").status_code == 200
    approve(w)
    stale(submit(w, None), "not shown yet")


def test_questions_never_shown_need_no_version(world):
    """A paper exam: students upload scans, and the questions are not shown in SNAPTIX."""
    w = without_sheets(world)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200
    page = opened(w)
    assert page["questions_available"] is False and page["questions_version"] is None
    assert submit(w, None).status_code == 201


def test_questions_shown_after_the_page_was_opened_must_be_seen_first(world):
    w = without_sheets(world)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200
    page = opened(w)
    show_questions(w)
    stale(submit(w, page["questions_version"]))


def test_the_version_does_not_open_the_route_to_anyone_else(open_):
    w = open_
    version = opened(w)["questions_version"]
    for who, code in (("sue", 404), ("alice", 403), ("gina", 403), ("admin", 403)):
        assert submit(w, version, who).status_code == code, who
    assert sheets(w) == 0


def test_a_second_sheet_is_refused_as_before(open_):
    w = open_
    version = opened(w)["questions_version"]
    assert submit(w, version).status_code == 201
    r = submit(w, version, seed=71)
    assert r.status_code == 409 and "already submitted" in r.json()["detail"]


# ---------- races ----------
def _correct_in(db, w):
    """A whole correction in one open transaction: hide, edit, approve, show."""
    a = db.get(m.Assessment, uuid.UUID(aid(w)))
    student_portal.update_access(db, a, "Alice", {"questions_visible": False})
    sq = db.get(m.SubQuestion, uuid.UUID(items(w)[0]["id"]))
    assert materials_service.edit_subquestion(db, sq, text="Corrected meanwhile", max_marks=None, model_answer=None,
                                              criteria=None, actor="Alice")
    materials_service.approve_assessment(db, a, "Alice")
    student_portal.update_access(db, a, "Alice", {"questions_visible": True})


def test_a_submission_during_a_correction_waits_and_is_refused(open_):
    w = open_
    version = opened(w)["questions_version"]
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        _correct_in(db, w)
        pending = pool.submit(submit, w, version)
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        stale(pending.result(timeout=20))
    assert sheets(w) == 0


def test_a_correction_during_a_submission_waits_and_is_refused(open_):
    w = open_
    version, sq = opened(w)["questions_version"], items(w)[0]["id"]
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        user = db.get(m.User, w["ids"]["sam"])
        a, student = student_portal.assigned_assessment(db, user, uuid.UUID(aid(w)))
        student_portal.student_upload(db, a, student, user, filename="mine.png", content=png(72),
                                      questions_version=version)
        pending = pool.submit(access, w["alice"], aid(w), questions_visible=False)
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        assert pending.result(timeout=20).status_code == 200  # hiding is allowed, and lifts nothing
    locked(w["alice"].request("PATCH", f"/assessments/{aid(w)}/subquestions/{sq}", json={"text": "Slipped in"}))
    assert sheets(w) == 1
