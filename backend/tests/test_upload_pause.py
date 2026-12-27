"""Open student uploads that stop because of the faculty (new marking material, hidden questions): students are told, and
the time is given back when uploads work again.

Uses the world of test_assessment_access: Alice owns X, Sam (R001) is its student. A fixed clock. Made-up people only. On
SQLite, and on PostgreSQL when configured."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import materials_service, student_notices, upload_pause
from backend.app.services.audit import Actor
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_content_lock import aid, edit, show_questions, upload, without_sheets
from backend.tests.test_student_notices import _own_sheet, _second_waits_for_first, approve, fingerprint, hide, notices, page
from backend.tests.test_student_portal import access

START = datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)
DEADLINE = START + timedelta(hours=5)


def minutes(n) -> timedelta:
    return timedelta(minutes=n)


@pytest.fixture()
def clock(monkeypatch):
    class Clock:
        time = START

        def forward(self, n):
            self.time += minutes(n)
    c = Clock()
    monkeypatch.setattr(upload_pause, "now", lambda: c.time)
    return c


@pytest.fixture()
def open_(world, clock):
    """Questions shown, uploads open until DEADLINE, nobody has submitted."""
    w = without_sheets(world)
    show_questions(w)
    assert access(w["alice"], aid(w), student_uploads_open=True, uploads_close_at=DEADLINE.isoformat()).status_code == 200
    return w


def change(w, text="A better model answer."):
    r = edit(w, model_answer=text)
    assert r.status_code == 200, r.text


def deadline(w):
    value = page(w)["uploads_close_at"]
    return value and datetime.fromisoformat(value)


def submit(w, seed=42):
    seen = page(w)
    return w["sam"].post(f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(seed))},
                         data={"questions_version": seen["questions_version"] or "",
                               "instructions_version": seen["instructions_version"] or ""})


def kinds(w) -> list:
    return [n["kind"] for n in notices(w["sam"])]


def rows(action) -> list:
    with new_session() as db:
        return [r.payload for r in db.query(m.AuditLog).filter_by(action=action).order_by(m.AuditLog.created_at)]


# ---------- new marking material ----------
@pytest.mark.parametrize("how", ["edit", "upload"])
def test_a_change_pauses_uploads_tells_students_and_keeps_sheets(open_, clock, how):
    w = open_
    w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": "R077", "student_name": "P"},
                    files={"file": ("p.png", png(77))})
    before = fingerprint("submissions", "student_responses")
    if how == "edit":
        change(w)
    else:
        assert upload(w, "notes", b"More notes.").status_code == 201
    assert page(w)["uploads"] == "paused" and not page(w)["can_upload"] and page(w)["questions"]
    r = submit(w)
    assert r.status_code == 422 and "Uploads are paused while your faculty updates the marking material" in r.json()["detail"]
    assert "Your deadline will be moved" in r.json()["detail"]
    [n] = notices(w["sam"])
    assert (n["kind"], n["reason"], n["details"]) == ("uploads_paused", None, {"deadline": DEADLINE.isoformat()})
    [row] = rows("assessment.uploads_paused")
    assert row == {"since": START.isoformat(), "deadline": DEADLINE.isoformat(), "students_told": 2}
    assert fingerprint("submissions", "student_responses") == before
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["student_uploads"] == "paused"


def test_the_deadline_moves_by_all_the_time_lost_once(open_, clock):
    w = open_
    change(w)
    clock.forward(50)
    change(w, "Better still.")  # does not start again, nor tell students again
    clock.forward(40)
    approve(w)
    assert deadline(w) == DEADLINE + minutes(90) and page(w)["uploads"] == "open"
    assert kinds(w) == ["uploads_resumed", "uploads_paused"]
    assert notices(w["sam"])[0]["details"] == {"deadline": (DEADLINE + minutes(90)).isoformat(), "moved": True}
    assert rows("assessment.uploads_resumed") == [{
        "since": START.isoformat(), "deadline": {"from": DEADLINE.isoformat(), "to": (DEADLINE + minutes(90)).isoformat()},
        "students_told": 1}]
    clock.forward(5)
    approve(w)  # again, without a change
    assert deadline(w) == DEADLINE + minutes(90) and len(kinds(w)) == 2
    assert submit(w).status_code == 201


@pytest.mark.parametrize("left, lost, expected_from_start", [
    (300, 1, 360),     # a short pause gives at least an hour
    (300, 90, 390),    # a longer one all of it
    (2, 180, 240),     # hardly any time was left: an hour from now, not two minutes
    (2, 1, 62),
    (30, 45, 105),     # it passed during the pause: an hour from now
])
def test_every_student_gets_the_time_back_and_at_least_an_hour(open_, clock, left, lost, expected_from_start):
    w = open_
    assert access(w["alice"], aid(w), uploads_close_at=(START + minutes(left)).isoformat()).status_code == 200
    change(w)
    clock.forward(lost)
    approve(w)
    assert deadline(w) == START + minutes(expected_from_start)
    assert deadline(w) >= clock.time + minutes(59) and page(w)["uploads"] == "open"


def test_a_new_deadline_is_a_whole_minute_and_never_earlier(open_, clock):
    w = open_
    clock.time += timedelta(seconds=10)
    change(w)
    clock.time += timedelta(minutes=70, seconds=1, microseconds=5)
    approve(w)
    assert deadline(w) == DEADLINE + minutes(71)


def test_after_the_deadline_nothing_is_paused_and_nothing_moves(open_, clock):
    w = open_
    clock.forward(301)
    change(w)
    assert page(w)["uploads"] == "not_ready" and notices(w["sam"]) == []
    clock.forward(100)
    approve(w)
    assert deadline(w) == DEADLINE and page(w)["uploads"] == "deadline_passed" and notices(w["sam"]) == []


def test_without_a_deadline_students_are_told_and_nothing_moves(open_, clock):
    w = open_
    assert access(w["alice"], aid(w), uploads_close_at=None).status_code == 200
    change(w)
    assert "deadline" not in submit(w).json()["detail"]
    clock.forward(90)
    approve(w)
    assert deadline(w) is None and page(w)["uploads"] == "open"
    assert notices(w["sam"])[0]["details"] == {"deadline": None, "moved": False}


@pytest.mark.parametrize("uploads_open", [True, False])
def test_uploads_that_never_worked_are_not_paused(world, clock, uploads_open):
    """Switched on before the first approval, or never."""
    w = world
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "New"}).json()["id"]
    fresh = {**w, "X": {**w["X"], "id": a}}
    w["alice"].post(f"/assessments/{a}/students", json={"students": [{"roll_no": "R001"}]})
    assert access(w["alice"], a, student_uploads_open=uploads_open, uploads_close_at=DEADLINE.isoformat()).status_code == 200
    for kind, content in (("question_paper", b"Q1(a) What is UDP? [4 marks]\n"), ("model_answer", b"Q1(a) A protocol.\n")):
        assert upload(fresh, kind, content).status_code == 201
    clock.forward(90)
    approve(fresh)
    assert deadline(fresh) == DEADLINE and notices(w["sam"]) == []


# ---------- the owner's own settings during a pause ----------
def test_an_approval_does_not_switch_uploads_on_that_the_owner_switched_off(open_, clock):
    w = open_
    change(w)
    clock.forward(30)
    assert access(w["alice"], aid(w), student_uploads_open=False).status_code == 200
    clock.forward(60)
    approve(w)
    assert page(w)["uploads"] == "closed" and deadline(w) == DEADLINE and kinds(w) == ["uploads_paused"]
    clock.forward(30)
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200  # the time was lost all along
    assert deadline(w) == DEADLINE + minutes(120) and kinds(w)[0] == "uploads_resumed"


def test_a_deadline_the_owner_sets_during_a_pause_counts_from_then(open_, clock):
    w = open_
    change(w)
    clock.forward(200)
    chosen = START + minutes(600)
    assert access(w["alice"], aid(w), uploads_close_at=chosen.isoformat()).status_code == 200
    clock.forward(70)
    approve(w)
    assert deadline(w) == chosen + minutes(70)


def test_an_owner_who_ends_the_uploads_during_a_pause_is_obeyed(open_, clock):
    w = open_
    change(w)
    clock.forward(200)
    past = START + minutes(100)
    assert access(w["alice"], aid(w), uploads_close_at=past.isoformat()).status_code == 200
    clock.forward(70)
    approve(w)
    assert deadline(w) == past and page(w)["uploads"] == "deadline_passed" and kinds(w) == ["uploads_paused"]


def test_a_deadline_set_while_showing_the_questions_again_is_taken_as_it_is(open_, clock):
    w = open_
    assert hide(w).status_code == 200
    clock.forward(200)
    chosen = START + minutes(600)
    assert access(w["alice"], aid(w), questions_visible=True, uploads_close_at=chosen.isoformat()).status_code == 200
    assert deadline(w) == chosen and page(w)["uploads"] == "open" and kinds(w) == ["uploads_resumed", "questions_hidden"]


# ---------- hidden questions ----------
def test_time_while_the_questions_are_hidden_is_given_back_when_they_are_shown_again(open_, clock):
    w = open_
    assert hide(w).status_code == 200
    assert notices(w["sam"])[0]["details"] == {"deadline_moves": True}
    clock.forward(400)  # past the deadline
    assert page(w)["uploads"] == "paused" and page(w)["uploads_wait_for_questions"]
    assert "while the questions are hidden" in submit(w).json()["detail"]
    assert access(w["alice"], aid(w), questions_visible=True).status_code == 200
    assert deadline(w) == DEADLINE + minutes(400) and page(w)["questions"] and page(w)["uploads"] == "open"
    assert kinds(w) == ["uploads_resumed", "questions_hidden"]


def test_a_correction_while_hidden_counts_as_one_interruption(open_, clock):
    w = open_
    assert hide(w).status_code == 200
    clock.forward(30)
    assert edit(w, text="Corrected question?").status_code == 200
    clock.forward(30)
    approve(w)
    assert deadline(w) == DEADLINE  # students cannot read the questions yet
    clock.forward(30)
    assert access(w["alice"], aid(w), questions_visible=True).status_code == 200
    assert deadline(w) == DEADLINE + minutes(90)
    assert kinds(w) == ["uploads_resumed", "uploads_paused", "questions_hidden"]
    assert submit(w).status_code == 201


def test_shown_again_before_the_approval_waits_for_the_approval(open_, clock):
    w = open_
    assert hide(w).status_code == 200
    assert edit(w, text="Corrected question?").status_code == 200
    clock.forward(45)
    assert access(w["alice"], aid(w), questions_visible=True).status_code == 200
    assert deadline(w) == DEADLINE and page(w)["uploads"] == "paused"
    clock.forward(45)
    approve(w)
    assert deadline(w) == DEADLINE + minutes(90) and page(w)["questions"][0]["text"] == "Corrected question?"


def test_hiding_while_uploads_are_closed_promises_nothing(open_, clock):
    w = open_
    assert access(w["alice"], aid(w), student_uploads_open=False).status_code == 200
    assert hide(w).status_code == 200
    assert notices(w["sam"])[0]["details"] == {"deadline_moves": False}
    clock.forward(90)
    assert access(w["alice"], aid(w), questions_visible=True, student_uploads_open=True).status_code == 200
    assert deadline(w) == DEADLINE


# ---------- all or nothing, and at the same moment ----------
def test_a_failed_approval_moves_nothing(open_, clock, monkeypatch):
    w = open_
    change(w)
    clock.forward(90)
    real = student_notices.tell

    def fail(*a, **kw):
        raise RuntimeError("the database went away")
    with monkeypatch.context() as broken:
        broken.setattr(student_notices, "tell", fail)
        with pytest.raises(RuntimeError):
            w["alice"].post(f"/assessments/{aid(w)}/approve")
    assert student_notices.tell is real
    assert deadline(w) == DEADLINE and page(w)["uploads"] == "paused" and kinds(w) == ["uploads_paused"]
    approve(w)
    assert deadline(w) == DEADLINE + minutes(90)


def _x(db, w):
    return db.get(m.Assessment, uuid.UUID(aid(w)))


def _edit_in(db, w):
    sq = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == uuid.UUID(aid(w)),
                                                         m.SubQuestion.full_id == "Q1a").one()
    materials_service.edit_subquestion(db, sq, text=None, max_marks=None, model_answer="A better one.", criteria=None,
                                       actor=Actor("Alice"))


def test_a_sheet_that_waited_for_an_edit_is_refused_with_the_reason(open_, clock):
    w = open_
    r = _second_waits_for_first(lambda db: _edit_in(db, w), lambda: submit(w))
    assert r.status_code == 422 and "paused" in r.json()["detail"]


def test_a_sheet_that_came_first_is_kept(open_, clock):
    w = open_
    assert _second_waits_for_first(lambda db: _own_sheet(db, w), lambda: edit(w, model_answer="Better.")).status_code == 200
    assert len(page(w)["submissions"]) == 1 and page(w)["uploads"] == "paused"


def test_two_approvals_at_once_give_the_time_back_once(open_, clock):
    w = open_
    change(w)
    clock.forward(90)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: w["alice"].post(f"/assessments/{aid(w)}/approve").status_code, range(2)))
    assert answers == [200, 200]
    assert deadline(w) == DEADLINE + minutes(90) and kinds(w) == ["uploads_resumed", "uploads_paused"]


def test_settings_saved_during_an_edit_wait_for_it(open_, clock):
    w = open_
    r = _second_waits_for_first(lambda db: _edit_in(db, w), lambda: access(w["alice"], aid(w), student_uploads_open=False))
    assert r.status_code == 200 and r.json()["uploads"] == "closed"
    with new_session() as db:
        assert _x(db, w).uploads_interrupted_at is not None
