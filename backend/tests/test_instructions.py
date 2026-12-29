"""Instructions are locked once a student has submitted under them, corrected only with a reason that students read, and
every version stays readable. Every sheet records the questions and instructions it was uploaded for.

Uses the world of test_assessment_access: Alice owns X, Sam (R001) is its student. Made-up people only. On SQLite, and
on PostgreSQL when configured."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import instructions, student_notices, student_portal
from backend.app.services.audit import Actor
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import (  # noqa: F401 (with_result is a fixture)
    aid, edit, publish_result, show_questions, student_view, unpublish_result, with_result, without_sheets,
)
from backend.tests.test_student_notices import (
    _second_waits_for_first, approve, audit_row, fingerprint, hide, notices, page,
)
from backend.tests.test_student_portal import access, new_student
from backend.tests.test_upload_pause import submit

FIRST, SECOND = "Answer any two.", "Answer all questions."
REASON = "All parts count."


@pytest.fixture()
def open_(world):
    """Uploads open with instructions, no questions shown. Gina and Pat grade it."""
    w = without_sheets(world)
    for grader in ("gina", "pat"):
        assert w["alice"].post(f"/assessments/{aid(w)}/members", json={"email": f"{grader}@example.test", "role": "grader"}
                               ).status_code == 200
    assert access(w["alice"], aid(w), student_uploads_open=True, instructions=FIRST).status_code == 200
    return w


@pytest.fixture()
def answered(open_):
    assert submit(open_).status_code == 201
    return open_


def ordinary(w, text=SECOND):
    return access(w["alice"], aid(w), instructions=text)


def correct(w, text=SECOND, reason=REASON, who="alice", until=None):
    return w[who].post(f"/assessments/{aid(w)}/instructions/corrections", json={"instructions": text, "reason": reason, "replacements_until": until})


def versions(w, who="gina"):
    return w[who].get(f"/assessments/{aid(w)}/instructions")


def sheet(w, sid=None) -> dict:
    with new_session() as db:
        sid = sid or str(db.query(m.Submission).filter_by(assessment_id=uuid.UUID(aid(w))).one().id)
    r = w["alice"].get(f"/submissions/{sid}")
    assert r.status_code == 200, r.text
    return r.json()


# ---------- the lock ----------
def test_instructions_change_freely_until_a_student_submits(open_):
    w = open_
    assert ordinary(w).status_code == 200 and ordinary(w, FIRST).status_code == 200
    w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": "R077", "student_name": "P"},
                    files={"file": ("p.png", png(77))})  # a paper sheet: the page did not instruct its student
    assert ordinary(w).status_code == 200
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["instructions_answered"] is False
    assert submit(w).status_code == 201
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["instructions_answered"] is True
    r = ordinary(w, FIRST)
    assert r.status_code == 409 and "correct the instructions with a reason" in r.json()["detail"]
    assert page(w)["instructions"] == SECOND and notices(w["sam"]) == []
    assert ordinary(w, f" {SECOND} ").status_code == 200  # the same text is not a change


def test_the_refusal_for_shown_and_answered_questions_names_the_correction_too(open_):
    w = open_
    show_questions(w)
    assert submit(w).status_code == 201
    r = ordinary(w)
    assert r.status_code == 409 and "correct the instructions with a reason" in r.json()["detail"]
    assert "correct the instructions" not in edit(w, text="Another question?").json()["detail"]


# ---------- correcting ----------
@pytest.mark.parametrize("text, reason, message", [
    (SECOND, "", "reason"), (SECOND, " \u200b", "reason"), (SECOND, "x" * 501, "reason"), (FIRST, REASON, "present"),
    (f" {FIRST}\n", REASON, "present"), ("", REASON, "Write"), ("\u200b", REASON, "Write"), ("x" * 5001, REASON, "")])
def test_a_correction_that_cannot_be_saved_changes_nothing(answered, text, reason, message):
    w = answered
    before = fingerprint("assessments", "audit_logs", "student_notices", "submissions")
    r = correct(w, text, reason)
    assert r.status_code == 422 and message in str(r.json()["detail"])
    assert fingerprint("assessments", "audit_logs", "student_notices", "submissions") == before


def test_instructions_that_are_not_locked_are_not_corrected(open_):
    r = correct(open_)
    assert r.status_code == 422 and "student settings" in r.json()["detail"] and page(open_)["instructions"] == FIRST


@pytest.mark.parametrize("who, status", [("gina", 403), ("pat", 403), ("bob", 404), ("admin", 403), ("sam", 403)])
def test_only_the_owner_corrects(answered, who, status):
    assert correct(answered, who=who).status_code == status and page(answered)["instructions"] == FIRST


def test_a_correction_tells_every_student_and_touches_no_record(answered):
    w = answered
    nia = new_student(w, "R010", "nia@example.test")
    records = fingerprint()
    assert correct(w).status_code == 200
    assert fingerprint() == records
    for who in (w["sam"], nia):
        [n] = notices(who)
        assert (n["kind"], n["reason"], n["details"]) == ("instructions_corrected", REASON, {"from": FIRST, "to": SECOND})
        assert "Alice" not in str(n)
    row = audit_row("assessment.instructions_corrected")
    assert row.actor_user_id == w["ids"]["alice"]
    assert row.payload == {"from": FIRST, "to": SECOND, "reason": REASON, "students_told": 2}
    assert page(w)["instructions"] == SECOND and page(w)["submissions"]


def test_an_open_page_with_the_earlier_instructions_is_refused(answered):
    w = answered
    nia = new_student(w, "R010", "nia@example.test")
    seen = nia.get(f"/students/me/assessments/{aid(w)}").json()["instructions_version"]
    assert correct(w).status_code == 200
    r = nia.post(f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(43))},
                 data={"instructions_version": seen})
    assert r.status_code == 409 and "instructions have changed" in r.json()["detail"]


def test_not_while_a_result_is_published(with_result):
    w = with_result
    assert correct(w).status_code == 409
    unpublish_result(w)
    show_questions(w)
    result = fingerprint("assessment_results", "human_reviews")
    assert correct(w).status_code == 200  # shown and answered: locked, so corrected
    assert fingerprint("assessment_results", "human_reviews") == result
    publish_result(w)
    assert correct(w, "Again.").status_code == 409 and student_view(w)["instructions"] == SECOND


def test_a_failing_notice_undoes_the_correction(answered, monkeypatch):
    def fail(*a, **kw):
        raise RuntimeError("the database went away")
    before = fingerprint("assessments", "audit_logs")
    with monkeypatch.context() as broken:
        broken.setattr(student_notices, "tell", fail)
        with pytest.raises(RuntimeError):
            correct(answered)
    assert fingerprint("assessments", "audit_logs") == before


# ---------- history ----------
def test_members_read_every_version_from_the_original_on(open_):
    w = open_
    assert ordinary(w, "Answer any three.").status_code == 200
    assert submit(w).status_code == 201
    assert correct(w).status_code == 200 and correct(w, FIRST, "Sorry, any two after all.").status_code == 200
    rows = versions(w).json()
    assert [(r["version"], r["text"], r["correction"], r["reason"]) for r in rows] == [
        (1, FIRST, False, None), (2, "Answer any three.", False, None), (3, SECOND, True, REASON),
        (4, FIRST, True, "Sorry, any two after all.")]
    assert all(r["by"] and r["at"] for r in rows) and rows[0]["version_id"] == rows[3]["version_id"]
    for who, status in (("alice", 200), ("pat", 200), ("bob", 404), ("admin", 403), ("sam", 403)):
        assert versions(w, who).status_code == status, who


def test_a_first_text_without_an_audit_row_is_still_the_original(world):
    w = without_sheets(world)
    assert versions(w, "alice").json() == []
    with new_session() as db:
        db.get(m.Assessment, uuid.UUID(aid(w))).instructions = FIRST
        db.commit()
    assert [(r["text"], r["at"]) for r in versions(w, "alice").json()] == [(FIRST, None)]
    assert ordinary(w).status_code == 200
    assert [r["text"] for r in versions(w, "alice").json()] == [FIRST, SECOND]


# ---------- what a sheet was uploaded for ----------
def test_a_students_sheet_keeps_the_task_it_was_written_for(open_):
    w = open_
    show_questions(w)
    shown = page(w)["questions"]
    assert submit(w).status_code == 201
    task = sheet(w)["task"]
    assert (task["by_student"], task["questions_shown"], task["questions"], task["instructions"]) == (True, True, shown, FIRST)
    assert (task["instructions_current"], task["questions_current"]) == (True, True)

    assert correct(w).status_code == 200
    assert edit(w, model_answer="A better model answer.").status_code == 200
    approve(w)
    assert hide(w).status_code == 200
    after = sheet(w)["task"]
    assert after == {**task, "instructions_current": False}


@pytest.mark.parametrize("shown", ["never", "now", "hidden again"])
def test_a_sheet_faculty_upload_records_what_was_in_force(world, shown):
    w = without_sheets(world)
    if shown != "never":
        show_questions(w)
    if shown == "hidden again":
        assert hide(w).status_code == 200
    r = w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": "R001", "student_name": "S"},
                        files={"file": ("p.png", png(77))})
    assert r.status_code == 201
    task = sheet(w)["task"]
    assert (task["by_student"], task["questions_shown"], task["instructions"]) == (False, shown != "never", "")
    assert [q["id"] for q in task["questions"]] == ["Q1a", "Q1b"] and "SYN-ACK and the client" not in str(task)


def test_processing_marking_and_publishing_do_not_change_the_record(with_result):
    w = with_result
    with new_session() as db:
        sub = db.get(m.Submission, uuid.UUID(w["X"]["submission"]))
        assert sub.task and sub.task["questions_version"]
        sub.task = None  # as a sheet from before the record existed
        db.commit()
    unpublish_result(w)
    assert w["alice"].post(f"/submissions/{w['X']['submission']}/evaluate", params={"sync": "true", "force": "true"}).status_code == 202
    assert sheet(w, w["X"]["submission"])["task"] is None  # never filled in afterwards


# ---------- at the same moment ----------
@pytest.mark.parametrize("change, status, instructions_after", [(ordinary, 409, FIRST), (correct, 200, SECOND)])
def test_a_change_that_waited_for_the_first_sheet_finds_the_instructions_locked(open_, change, status, instructions_after):
    w = open_
    seen = page(w)["instructions_version"]

    def own_sheet(db):
        user = db.get(m.User, w["ids"]["sam"])
        a, student = student_portal.assigned_assessment(db, user, uuid.UUID(aid(w)))
        student_portal.student_upload(db, a, student, user, filename="mine.png", content=png(72), instructions_version=seen)
    assert _second_waits_for_first(own_sheet, lambda: change(w)).status_code == status
    assert sheet(w)["task"]["instructions"] == FIRST and page(w)["instructions"] == instructions_after


def test_a_sheet_that_waited_for_a_correction_is_refused(answered):
    w = answered
    nia = new_student(w, "R010", "nia@example.test")
    seen = nia.get(f"/students/me/assessments/{aid(w)}").json()["instructions_version"]

    def correction(db):
        instructions.correct(db, db.get(m.Assessment, uuid.UUID(aid(w))), Actor("Alice"), SECOND, REASON, None)
    r = _second_waits_for_first(correction, lambda: nia.post(
        f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(43))}, data={"instructions_version": seen}))
    assert r.status_code == 409 and "instructions have changed" in r.json()["detail"]
