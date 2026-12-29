"""Hiding shown questions and removing a student: both need a reason, tell the student, and destroy nothing. Shown
questions stay visible while the materials wait for approval.

Uses the world of test_assessment_access: Alice owns X (Sam's sheet, R001), Bob owns Y (Sue). Made-up people only. On
SQLite, and on PostgreSQL when configured."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import student_notices, student_portal
from backend.app.services.audit import Actor
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import (  # noqa: F401 (with_result is a fixture)
    aid, edit, show_questions, student_view, upload, with_result, without_sheets,
)
from backend.tests.test_student_portal import access, new_student, upload as own_upload

REASON = "Question 1 was printed wrong."
RECORDS = ("submissions", "student_responses", "evaluation_plans", "evaluation_tasks", "evaluation_results", "evidence",
           "criterion_scores", "human_reviews", "assessment_results", "subquestions", "model_answers", "rubrics", "documents")


def fingerprint(*tables) -> dict:
    """Every row of the academic records, column by column."""
    with new_session() as db:
        return {t: sorted(repr(tuple(r)) for r in db.execute(m.Base.metadata.tables[t].select())) for t in tables or RECORDS}


def hide(w, reason=REASON, who="alice", **extra):
    body = {"questions_visible": False, **extra}
    return access(w[who], aid(w), **body, **({} if reason is None else {"hide_reason": reason}))


def remove(w, roll="R001", reason=REASON, who="alice"):
    body = {} if reason is None else {"json": {"reason": reason}}
    return w[who].request("DELETE", f"/assessments/{aid(w)}/students/{roll}", **body)


def notices(who) -> list:
    r = who.get("/students/me/notices")
    assert r.status_code == 200, r.text
    return r.json()


def page(w) -> dict:
    return w["sam"].get(f"/students/me/assessments/{aid(w)}").json()


def on_page(w) -> list:
    return [q["id"] for q in page(w)["questions"]]


def audit_row(action: str) -> m.AuditLog:
    with new_session() as db:
        return db.query(m.AuditLog).filter_by(action=action).order_by(m.AuditLog.created_at.desc()).first()


def approve(w):
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200


def access_now(w):
    return w["alice"].get(f"/assessments/{aid(w)}/student-access").json()


def nothing_changed(w, before):
    with new_session() as db:
        assert db.query(m.StudentNotice).count() == 0
    assert (access_now(w), fingerprint()) == before


# ---------- hiding ----------
@pytest.mark.parametrize("reason", [None, "", "  \n ", "\u200b\u2060", "x" * 501, "bell \x07"])
@pytest.mark.parametrize("answered", [True, False])
def test_hiding_shown_questions_without_a_usable_reason_changes_nothing(world, reason, answered):
    w = world if answered else without_sheets(world)
    show_questions(w)
    before = access_now(w), fingerprint()
    r = hide(w, reason)
    assert r.status_code == 422 and "Nothing was changed" in r.json()["detail"]
    assert on_page(w) == ["Q1a", "Q1b"]
    nothing_changed(w, before)


def test_hiding_tells_every_assigned_student_and_records_it(with_result):
    w = with_result
    show_questions(w)
    nia = new_student(w, "R010", "nia@example.test")
    records, result = fingerprint(), student_view(w)["results"]
    assert hide(w, f"  {REASON}\nSorry. <b>1</b> ").status_code == 200
    text = f"{REASON}\nSorry. <b>1</b>"

    for who in (w["sam"], nia):
        [n] = notices(who)
        assert (n["kind"], n["reason"], n["assessment"], n["assessment_id"]) == ("questions_hidden", text, "Quiz X", aid(w))
        assert set(n) == {"id", "assessment_id", "assessment", "kind", "reason", "details", "at"} and n["at"].endswith("+00:00")
        assert "Alice" not in str(n) and str(w["ids"]["alice"]) not in str(n) and "R0" not in str(n)
    assert notices(w["sue"]) == []  # another assessment

    row = audit_row("assessment.student_access_changed")
    assert row.actor_user_id == w["ids"]["alice"]
    assert (row.payload["hide_reason"], row.payload["questions_hidden"], row.payload["students_told"]) == (text, ["Q1a", "Q1b"], 2)
    assert on_page(w) == [] and student_view(w)["results"] == result  # a published result still shows its questions
    assert fingerprint() == records


@pytest.mark.parametrize("who, status", [("gina", 403), ("pat", 403), ("bob", 404), ("admin", 403), ("sam", 403)])
def test_only_the_owner_hides_or_removes(world, who, status):
    w = rostered(world)
    show_questions(w)
    before = access_now(w), fingerprint()
    assert hide(w, who=who).status_code == status and remove(w, who=who).status_code == status
    nothing_changed(w, before)


def test_a_change_that_hides_nothing_needs_no_reason_and_tells_nobody(world):
    w = without_sheets(world)
    assert hide(w, None).status_code == 200  # they were never shown
    show_questions(w)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200
    assert access(w["alice"], aid(w), questions_visible=True).status_code == 200
    assert notices(w["sam"]) == []


@pytest.mark.parametrize("field", ["questions_visible", "student_uploads_open"])
def test_null_is_not_an_answer_to_yes_or_no(world, field):
    w = world
    show_questions(w)
    before = access_now(w), fingerprint()
    assert access(w["alice"], aid(w), **{field: None}, hide_reason=REASON).status_code == 422
    nothing_changed(w, before)
    assert access(w["alice"], aid(w), uploads_close_at=None).status_code == 200  # this one still clears the deadline


def test_a_failing_notice_undoes_the_whole_change(world, monkeypatch):
    w = rostered(world)
    show_questions(w)
    before = access_now(w), fingerprint()

    def fail(*a, **kw):
        raise RuntimeError("the database went away")
    with monkeypatch.context() as broken:
        broken.setattr(student_notices, "tell", fail)
        for attempt in (hide, remove):
            with pytest.raises(RuntimeError):
                attempt(w)
    assert [r["on_roster"] for r in w["alice"].get(f"/assessments/{aid(w)}/students").json()] == [True]
    nothing_changed(w, before)


def test_a_showing_without_its_own_audit_row_still_locks_the_questions(world):
    """E.g. after a direct database change: the row about hiding says that they were visible."""
    w = world
    with new_session() as db:
        db.get(m.Assessment, uuid.UUID(aid(w))).questions_visible = True
        db.commit()
    assert hide(w).status_code == 200
    assert edit(w, text="Another question?").status_code == 409


# ---------- notices ----------
def test_no_route_changes_a_notice_and_only_students_have_them(world):
    w = world
    show_questions(w)
    assert hide(w).status_code == 200
    [n] = notices(w["sam"])
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in ("/students/me/notices", f"/students/me/notices/{n['id']}"):
            assert w["sam"].request(method, path).status_code in (404, 405)
    assert w["alice"].get("/students/me/notices").status_code == 403
    assert w["admin"].get("/students/me/notices").status_code == 403
    assert notices(w["sam"]) == [n]


def test_a_student_who_registers_later_reads_the_notice(world):
    w = without_sheets(world)
    show_questions(w)
    w["alice"].post(f"/assessments/{aid(w)}/students", json={"students": [{"roll_no": "R010", "name": "New"}]})
    assert hide(w).status_code == 200
    nia = new_student(w, "R010", "nia@example.test")
    assert [n["reason"] for n in notices(nia)] == [REASON]


# ---------- shown questions stay visible ----------
@pytest.mark.parametrize("change", ["model answer", "rubric", "notes", "model answers uploaded"])
def test_new_marking_material_does_not_make_shown_questions_disappear(world, change):
    w = without_sheets(world)
    show_questions(w)
    before = page(w)
    r = {"model answer": lambda: edit(w, model_answer="A better model answer."),
         "rubric": lambda: edit(w, criteria=[{"description": "Says SYN-ACK", "max_marks": 4}]),
         "notes": lambda: upload(w, "notes", b"Some notes."),
         "model answers uploaded": lambda: upload(w, "model_answer", b"Q1(a) A better answer.\nQ1(b) Names.\n")}[change]()
    assert r.status_code in (200, 201), r.text
    now = page(w)
    assert now["questions_available"] and now["questions"] == before["questions"]
    assert now["questions_version"] == before["questions_version"]
    assert "better" not in str(now) and not now["can_upload"]
    approve(w)
    assert page(w)["questions"] == before["questions"]


def test_a_corrected_question_is_shown_only_after_its_approval(world):
    w = without_sheets(world)
    show_questions(w)
    assert hide(w).status_code == 200
    assert edit(w, text="Corrected question?").status_code == 200
    assert access(w["alice"], aid(w), questions_visible=True).status_code == 200
    assert on_page(w) == []  # waiting for approval
    approve(w)
    assert page(w)["questions"][0]["text"] == "Corrected question?"


def test_a_sheet_is_accepted_for_the_questions_that_stayed_visible(world):
    w = without_sheets(world)
    show_questions(w)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200
    seen = page(w)
    assert edit(w, model_answer="A better model answer.").status_code == 200
    approve(w)
    r = w["sam"].post(f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(42))},
                      data={"questions_version": seen["questions_version"],
                            "instructions_version": seen["instructions_version"] or ""})
    assert r.status_code == 201, r.text


# ---------- removal from the roster ----------
def rostered(w):
    assert w["alice"].post(f"/assessments/{aid(w)}/students", json={"students": [{"roll_no": "R001"}]}).status_code == 200
    return w


@pytest.mark.parametrize("reason", [None, "", " ", "\u200b", "x" * 501])
def test_a_removal_without_a_usable_reason_changes_nothing(world, reason):
    w = rostered(world)
    before = access_now(w), fingerprint("assessment_students", *RECORDS)
    assert remove(w, reason=reason).status_code == 422
    with new_session() as db:
        assert db.query(m.StudentNotice).count() == 0
    assert (access_now(w), fingerprint("assessment_students", *RECORDS)) == before


def test_a_removed_student_without_a_sheet_loses_access_and_reads_why(world):
    w = without_sheets(world)
    show_questions(w)
    assert remove(w).status_code == 200
    assert w["sam"].get(f"/students/me/assessments/{aid(w)}").status_code == 404
    assert own_upload(w["sam"], aid(w)).status_code == 404
    [n] = notices(w["sam"])
    assert (n["kind"], n["reason"], n["details"], n["assessment"]) == ("removed", REASON, {"submitted": False}, "New")
    assert audit_row("roster.removed").payload == {"roll_no": "R001", "reason": REASON, "submitted": False}

    rostered(w)  # added again: access is back, the notice stays
    assert on_page(w) == ["Q1a", "Q1b"] and notices(w["sam"]) == [n]


def test_a_removed_student_keeps_sheet_marks_and_result(with_result):
    w = rostered(with_result)
    show_questions(w)
    before, view = fingerprint(), student_view(w)
    assert remove(w).status_code == 200
    assert fingerprint() == before and student_view(w) == view and view["results"]
    assert notices(w["sam"])[0]["details"] == {"submitted": True}


def test_a_removal_that_fails_tells_nobody(world):
    assert remove(world, roll="R404").status_code == 404
    with new_session() as db:
        assert db.query(m.StudentNotice).count() == 0


# ---------- at the same moment (row lock on PostgreSQL, write lock on SQLite) ----------
def _own_sheet(db, w):
    user = db.get(m.User, w["ids"]["sam"])
    a, student = student_portal.assigned_assessment(db, user, uuid.UUID(aid(w)))
    student_portal.student_upload(db, a, student, user, filename="mine.png", content=png(72),
                                  questions_version=page(w)["questions_version"])


def _removal(db, w):
    student_portal.remove_from_roster(db, db.get(m.Assessment, uuid.UUID(aid(w))), Actor("Alice"), "R001", REASON)


def _hiding(db, w):
    student_portal.update_access(db, db.get(m.Assessment, uuid.UUID(aid(w))), Actor("Alice"),
                                 {"questions_visible": False, "hide_reason": REASON})


def _second_waits_for_first(first, second):
    """`first(db)` runs and does not commit; `second()` starts and must wait for that commit."""
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        first(db)
        pending = pool.submit(second)
        try:
            with pytest.raises(TimeoutError):
                pending.result(timeout=1)
        finally:
            db.commit()
        return pending.result(timeout=20)


@pytest.fixture()
def open_(world):
    w = without_sheets(world)
    show_questions(w)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200
    return w


def _sheets(w) -> int:
    with new_session() as db:
        return db.query(m.Submission).filter_by(assessment_id=uuid.UUID(aid(w))).count()


def test_a_sheet_that_arrives_first_survives_the_removal(open_):
    w = open_
    assert _second_waits_for_first(lambda db: _own_sheet(db, w), lambda: remove(w)).status_code == 200
    assert _sheets(w) == 1 and notices(w["sam"])[0]["details"] == {"submitted": True}
    assert page(w)["submissions"]  # still the student's


def test_a_sheet_that_arrives_after_the_removal_is_refused(open_):
    w = open_
    version = page(w)["questions_version"]
    r = _second_waits_for_first(lambda db: _removal(db, w), lambda: w["sam"].post(
        f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(42))}, data={"questions_version": version}))
    assert r.status_code == 404 and _sheets(w) == 0
    assert notices(w["sam"])[0]["details"] == {"submitted": False}


def test_an_edit_that_waited_for_a_hiding_finds_the_questions_hidden(open_):
    w = open_
    assert _second_waits_for_first(lambda db: _hiding(db, w), lambda: edit(w, text="Corrected?")).status_code == 200
    assert on_page(w) == [] and [n["kind"] for n in notices(w["sam"])] == ["uploads_paused", "questions_hidden"]


def test_two_hidings_at_once_tell_students_once(open_):
    w = open_
    assert _second_waits_for_first(lambda db: _hiding(db, w), lambda: hide(w)).status_code == 200
    assert len(notices(w["sam"])) == 1
