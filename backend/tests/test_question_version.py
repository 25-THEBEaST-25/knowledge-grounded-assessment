"""A student's answer sheet is accepted only for the questions the student was shown.

The assignment names its questions' version; the upload sends it back. Faculty may still correct shown questions while
nobody has submitted, so a student can hold an older version. The races run on SQLite and PostgreSQL."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import content_lock, materials_service, student_portal
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import aid, edit, faculty_upload, graded, items, locked, show_questions, without_sheets
from backend.tests.test_student_portal import access


def opened(w, who="sam") -> dict:
    """The page the student has open."""
    r = w[who].get(f"/students/me/assessments/{aid(w)}")
    assert r.status_code == 200, r.text
    return r.json()


def submit(w, version, who="sam", seed=70, instructions=None):
    data = {k: v for k, v in (("questions_version", version), ("instructions_version", instructions)) if v is not None}
    return w[who].post(f"/students/me/assessments/{aid(w)}/submissions", data=data,
                       files={"file": ("mine.png", png(seed))})


def hide(w, **extra):
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.", **extra).status_code == 200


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
    student_portal.update_access(db, a, "Alice", {"questions_visible": False, "hide_reason": "A question was wrong."})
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
        pending = pool.submit(access, w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.")
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        assert pending.result(timeout=20).status_code == 200  # hiding is allowed, and lifts nothing
    locked(w["alice"].request("PATCH", f"/assessments/{aid(w)}/subquestions/{sq}", json={"text": "Slipped in"}))
    assert sheets(w) == 1


def test_the_version_is_the_same_in_every_process_and_release():
    """Pages stay open across a restart or an update. If this value has to change, every open page is refused once."""
    rows = [m.SubQuestion(full_id=i, text=t, max_marks=n, model_answer=m.ModelAnswer(text="-"))
            for i, t, n in (("Q1b", "Second \u2013 part?", 2.5), ("Q1a", "First part?", 4.0))]
    assert content_lock.questions_version(rows) == content_lock.questions_version(rows[::-1]) == (
        "8093c398fafb0a7f53a09874a80ade053d740640de99acac6b0c5f42242d5299")


# ---------- instructions ----------
@pytest.fixture(params=["questions not shown", "questions shown"])
def instructed(world, request):
    """Uploads open, with instructions; faculty change them as they may in that state."""
    w = without_sheets(world)
    shown = request.param == "questions shown"
    assert access(w["alice"], aid(w), student_uploads_open=True, instructions="Answer any two.",
                  questions_visible=shown).status_code == 200

    def change(text):
        if shown:
            locked(access(w["alice"], aid(w), instructions=text))  # not under the students' eyes
            hide(w)
        assert access(w["alice"], aid(w), instructions=text, questions_visible=shown).status_code == 200
    return w, change


def test_answers_to_older_instructions_are_refused_until_reloaded(instructed):
    w, change = instructed
    page = opened(w)
    change("Answer all questions.")
    for seen in (page["instructions_version"], None, "made up"):
        stale(submit(w, page["questions_version"], instructions=seen), "instructions have changed since you opened")
    assert sheets(w) == 0
    page = opened(w)
    assert page["instructions"] == "Answer all questions." and page["can_upload"] is True
    assert submit(w, page["questions_version"], instructions=page["instructions_version"]).status_code == 201


def test_removed_and_added_instructions_count_as_changes(instructed):
    w, change = instructed
    page = opened(w)
    change("")
    assert opened(w)["instructions_version"] is None
    stale(submit(w, page["questions_version"], instructions=page["instructions_version"]), "instructions have changed")
    page = opened(w)
    change("Upload by 5 pm.")
    stale(submit(w, page["questions_version"], instructions=None), "instructions have changed")


def test_administrative_changes_do_not_refuse_an_open_page(instructed):
    w, _ = instructed
    page = opened(w)
    for body in ({"uploads_close_at": "2099-01-01T10:00:00+00:00"}, {"student_uploads_open": False},
                 {"student_uploads_open": True}, {"instructions": "  Answer any two. "}):  # the same instructions
        assert access(w["alice"], aid(w), **body).status_code == 200
    assert w["alice"].post(f"/assessments/{aid(w)}/students", json={"students": [{"roll_no": "R050"}]}).status_code == 200
    assert submit(w, page["questions_version"], instructions=page["instructions_version"]).status_code == 201


def test_a_submission_during_a_change_of_instructions_waits_and_is_refused(world):
    w = without_sheets(world)
    assert access(w["alice"], aid(w), student_uploads_open=True, instructions="Answer any two.").status_code == 200
    page = opened(w)
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        student_portal.update_access(db, db.get(m.Assessment, uuid.UUID(aid(w))), "Alice", {"instructions": "Answer all."})
        pending = pool.submit(submit, w, None, instructions=page["instructions_version"])
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        stale(pending.result(timeout=20), "instructions have changed")
    assert sheets(w) == 0


# ---------- sheets faculty upload ----------
def confirmed_upload(w, roll="R001", seed=80, who="alice", confirm="true"):
    return w[who].post(f"/assessments/{aid(w)}/submissions",
                       data={"roll_no": roll, "student_name": "Student", "answers_current_questions": confirm},
                       files={"file": ("sheet.png", png(seed))})


def needs_confirmation(w):
    return w["alice"].get(f"/assessments/{aid(w)}").json()["questions_changed_since_shown"]


def test_a_paper_exam_needs_no_confirmation(world):
    """Never shown: corrected before and after sheets arrive, as faculty's own transcription."""
    w = without_sheets(world)
    for seed, roll, text in ((81, "R001", "First transcription"), (82, "R002", "Second transcription")):
        assert edit(w, text=text).status_code == 200
        approve(w)
        assert needs_confirmation(w) is False
        assert faculty_upload(w, seed, roll).status_code == 201


def test_unchanged_questions_need_no_confirmation(open_):
    w = open_
    assert faculty_upload(w, 81).status_code == 201
    hide(w)
    assert edit(w, model_answer="Better.").status_code == 200  # students never saw it
    approve(w)
    assert needs_confirmation(w) is False
    assert faculty_upload(w, 82, "R002").status_code == 201


@pytest.mark.parametrize("shown_again", [True, False])
def test_a_sheet_after_a_correction_needs_the_uploader_to_confirm_it(open_, shown_again):
    w = open_
    marks = graded()
    hide(w)
    assert edit(w, text="A corrected question").status_code == 200
    approve(w)
    if shown_again:
        show_questions(w)
    assert needs_confirmation(w) is True
    for r in (faculty_upload(w), confirmed_upload(w, confirm="false")):
        stale(r, "changed after students had seen them")
    assert sheets(w) == 0 and graded() == marks
    for who, code in (("bob", 404), ("admin", 404), ("sam", 403)):
        assert confirmed_upload(w, who=who).status_code == code, who

    r = confirmed_upload(w)
    assert r.status_code == 201
    stale(faculty_upload(w, 83), "changed after students had seen them")  # each sheet by itself
    with new_session() as db:
        [row] = db.query(m.AuditLog).filter_by(action="submission.uploaded", entity_id=r.json()["submission_id"])
        assert row.payload["answers_current_questions"] is True and row.actor_user_id == w["ids"]["alice"]
    locked(edit(w, text="Again?"))  # answered now, for good


def test_going_back_to_the_first_wording_still_needs_confirmation(open_):
    w = open_
    original = items(w)[0]["text"]
    for text in ("Second wording", original):
        hide(w)
        assert edit(w, text=text).status_code == 200
        approve(w)
        show_questions(w)
    stale(faculty_upload(w), "changed after students had seen them")


def test_a_confirmation_does_not_replace_approval(open_):
    w = open_
    hide(w)
    assert edit(w, text="A corrected question").status_code == 200
    r = confirmed_upload(w)
    assert r.status_code == 422 and "must be approved" in r.json()["detail"]


def test_a_faculty_sheet_during_a_correction_waits_and_needs_confirmation(open_):
    w = open_
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        _correct_in(db, w)
        pending = pool.submit(faculty_upload, w)
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        stale(pending.result(timeout=20), "changed after students had seen them")
    assert sheets(w) == 0
