"""A second answer sheet needs the owner's permission; the first one is kept, and only the current sheet is published.

Uses the world of test_assessment_access: Alice owns X, Sam (R001) has an evaluated answer sheet in it. A fixed clock.
Made-up people only. On SQLite, and on PostgreSQL when configured."""
import uuid
from datetime import timedelta

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import replacements, review_service, student_portal, submission_service
from backend.app.services.audit import Actor
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401
from backend.tests.test_content_lock import (
    aid, edit, faculty_upload, publish_result, show_questions, student_view, unpublish_result, upload, without_sheets,
)
from backend.tests.test_instructions import correct
from backend.tests.test_student_notices import _second_waits_for_first, approve, audit_row, fingerprint, hide, notices, page, remove
from backend.tests.test_student_portal import access, new_student
from backend.tests.test_upload_pause import START, clock, minutes, rows, submit  # noqa: F401

CLOSES = START + timedelta(hours=5)
REASON = "Page 2 was cut off."
RECORDS = ("submissions", "student_responses", "evaluation_plans", "evaluation_results", "criterion_scores", "human_reviews",
           "assessment_results")


@pytest.fixture()
def w(world, clock):
    return world


def open_uploads(w):
    assert access(w["alice"], aid(w), student_uploads_open=True).status_code == 200


def permit(w, reason=REASON, closes=CLOSES, who="alice", roll="R001", **more):
    return w[who].post(f"/assessments/{aid(w)}/students/{roll}/replacement",
                       json={"reason": reason, "closes_at": closes.isoformat(), **more})


def withdraw(w, reason="Not needed after all.", who="alice", roll="R001"):
    return w[who].request("DELETE", f"/assessments/{aid(w)}/students/{roll}/replacement", json={"reason": reason})


def first(w) -> str:
    return w["X"]["submission"]


def sheet(w, sid) -> dict:
    return w["alice"].get(f"/submissions/{sid}").json()


def publish(w, sid):
    return w["alice"].post(f"/submissions/{sid}/publish")


def record_of(sid) -> dict:
    """Every stored row of one sheet, column by column."""
    with new_session() as db:
        answers = [r.id for r in db.query(m.StudentResponse).filter_by(submission_id=uuid.UUID(sid))]
        plans = [p.id for p in db.query(m.EvaluationPlan).filter(m.EvaluationPlan.response_id.in_(answers))]
        out = {}
        for table, column, ids in (("submissions", "id", [uuid.UUID(sid)]), ("student_responses", "submission_id", [uuid.UUID(sid)]),
                                   ("assessment_results", "submission_id", [uuid.UUID(sid)]), ("evaluation_plans", "id", plans),
                                   ("evaluation_results", "response_id", answers), ("criterion_scores", "response_id", answers),
                                   ("human_reviews", "response_id", answers)):
            t = m.Base.metadata.tables[table]
            out[table] = sorted(repr(tuple(r)) for r in db.execute(t.select().where(t.c[column].in_(ids))))
        return out


def mark(w, sid):
    """Confirm, evaluate and review the new sheet as faculty do."""
    if sheet(w, sid)["status"] == "UPLOADED":
        assert w["alice"].post(f"/submissions/{sid}/process", params={"sync": "true"}).status_code == 202
    assert w["alice"].post(f"/submissions/{sid}/confirm-ocr").status_code == 200
    assert w["alice"].post(f"/submissions/{sid}/evaluate", params={"sync": "true"}).status_code in (200, 202)
    accept_all(w["alice"], {"responses": [r["id"] for r in sheet(w, sid)["responses"]]})


# ---------- without a permission ----------
def test_a_second_sheet_without_a_permission_is_refused_for_everyone(w):
    open_uploads(w)
    before = fingerprint(*RECORDS)
    r = submit(w)
    assert r.status_code == 409 and "already submitted" in r.json()["detail"]
    r = faculty_upload(w)
    assert r.status_code == 409 and "the owner first permits a replacement" in r.json()["detail"]
    assert faculty_upload(w, seed=1).json()["duplicate"] is True  # the same file again: still no new sheet
    assert fingerprint(*RECORDS) == before


@pytest.mark.parametrize("change, status, message", [
    ({"reason": ""}, 422, "reason"), ({"reason": "\u200b "}, 422, "reason"), ({"closes": START}, 422, "future"),
    ({"closes": CLOSES.replace(tzinfo=None)}, 422, "time zone"), ({"roll": "R999"}, 404, "not in"),
    ({"roll": "R002"}, 404, "no answer sheet"),
    ({"who": "gina"}, 403, ""), ({"who": "pat"}, 403, ""), ({"who": "bob"}, 404, ""), ({"who": "sam"}, 403, "")])
def test_a_permission_that_cannot_be_given_changes_nothing(w, change, status, message):
    before = fingerprint("replacement_permissions", "student_notices", "audit_logs")
    r = permit(w, **change)
    assert r.status_code == status and message in str(r.json()["detail"])
    assert fingerprint("replacement_permissions", "student_notices", "audit_logs") == before


def test_no_permission_while_the_materials_wait_for_approval(w):
    assert edit(w, model_answer="A better model answer.").status_code == 200
    r = permit(w)
    assert r.status_code == 409 and "Approve" in r.json()["detail"]


# ---------- the whole way ----------
def test_unpublish_replace_review_and_publish_again(w):
    publish_result(w)
    r = permit(w)
    assert r.status_code == 409 and "Unpublish it with a reason first" in r.json()["detail"]
    unpublish_result(w)
    assert permit(w).status_code == 201
    original = record_of(first(w))
    assert notices(w["sam"])[0]["kind"] == "replacement_permitted"

    seen = page(w)  # general uploads are closed: the permission stands on its own
    assert (seen["uploads"], seen["can_upload"], seen["replacement"]["state"]) == ("closed", True, "open")
    r = submit(w)
    assert r.status_code == 201
    new = r.json()["submission_id"]
    assert record_of(first(w)) == original
    assert [(s["id"], s["status"].startswith("Replaced")) for s in page(w)["submissions"]] == [(first(w), True), (new, False)]
    assert page(w)["can_upload"] is False and page(w)["replacement"] is None
    assert (sheet(w, first(w))["replaced_by"], sheet(w, new)["replaces"]) == (new, first(w))

    assert student_view(w)["results"] == []
    mark(w, new)
    assert publish(w, first(w)).status_code == 409 and publish(w, new).status_code == 200
    assert len(student_view(w)["results"]) == 1
    assert record_of(first(w)) == original
    assert submit(w, seed=44).status_code == 422  # uploads are closed again,
    open_uploads(w)
    assert submit(w, seed=44).status_code == 409  # and one permission is for one new sheet
    row = audit_row("submission.replaced")
    assert (row.entity_id, row.payload, row.actor_user_id) == (
        first(w), {"roll_no": "R001", "replacement": new}, w["ids"]["sam"])


def test_the_replaced_sheet_is_locked_and_leaves_the_queue(w):
    assert w["alice"].get(f"/assessments/{aid(w)}/dashboard").json()["review_queue"]
    assert permit(w).status_code == 201 and submit(w).status_code == 201
    original, sid = record_of(first(w)), first(w)
    response = w["X"]["responses"][0]
    for r in (w["alice"].post(f"/responses/{response}/review", json={"action": "ACCEPT"}),
              w["alice"].request("PATCH", f"/responses/{response}/text", json={"text": "Changed"}),
              w["alice"].post(f"/submissions/{sid}/confirm-ocr"),
              w["alice"].post(f"/submissions/{sid}/process", params={"force": "true"}),
              w["alice"].post(f"/submissions/{sid}/evaluate", params={"sync": "true", "force": "true"}),
              w["alice"].post(f"/submissions/{sid}/evaluate")):
        assert r.status_code == 409 and "was replaced by a newer one" in r.json()["detail"], r.text
    assert record_of(sid) == original
    board = w["alice"].get(f"/assessments/{aid(w)}/dashboard").json()
    assert not [q for q in board["review_queue"] if q["submission_id"] == sid]
    assert [(s["id"], bool(s["replaced_by"])) for s in board["submissions"]][0] == (sid, True)


def test_the_owner_uploads_the_replacement_for_the_student(w):
    open_uploads(w)
    assert permit(w, requested=True).status_code == 201
    [n] = notices(w["sam"])
    assert (n["reason"], n["details"]) == (REASON, {"deadline": CLOSES.isoformat(), "requested": True}) and "Alice" not in str(n)
    r = faculty_upload(w)
    assert r.status_code == 201
    assert sheet(w, first(w))["replaced_by"] == r.json()["submission_id"]
    assert submit(w).status_code == 409


def test_the_same_file_replaces_nothing(w):
    assert permit(w).status_code == 201
    r = submit(w, seed=1)
    assert r.status_code == 409 and "first sheet still counts" in r.json()["detail"]
    assert faculty_upload(w, seed=1).json()["duplicate"] is True
    assert page(w)["can_upload"] is True and submit(w).status_code == 201


def test_a_replacement_can_be_replaced_with_another_permission(w):
    assert permit(w).status_code == 201 and submit(w).status_code == 201
    assert permit(w).status_code == 201
    third = submit(w, seed=44).json()["submission_id"]
    assert [sheet(w, s["id"])["replaced_by"] for s in page(w)["submissions"]] == [third, third, None]


def test_a_page_with_older_questions_or_instructions_is_refused(w):
    assert permit(w).status_code == 201
    show_questions(w)
    r = w["sam"].post(f"/students/me/assessments/{aid(w)}/submissions", files={"file": ("a.png", png(42))},
                      data={"questions_version": "older"})
    assert r.status_code == 409 and "questions have changed" in r.json()["detail"]
    assert sheet(w, first(w))["replaced_by"] is None and submit(w).status_code == 201


def test_a_failing_audit_entry_leaves_neither_sheet_nor_use(w, monkeypatch):
    assert permit(w).status_code == 201
    before = fingerprint("submissions", "replacement_permissions")

    def fail(*a, **kw):
        raise RuntimeError("the database went away")
    with monkeypatch.context() as broken:
        broken.setattr(replacements, "use", fail)
        with pytest.raises(RuntimeError):
            submit(w)
    assert fingerprint("submissions", "replacement_permissions") == before
    assert submit(w).status_code == 201


# ---------- unused, late, withdrawn ----------
def test_an_unused_permission_ends_and_the_first_sheet_counts(w, clock):
    open_uploads(w)
    accept_all(w["alice"], w["X"])
    assert permit(w).status_code == 201
    r = publish(w, first(w))
    assert r.status_code == 409 and "may still send a replacement" in r.json()["detail"]
    assert permit(w).status_code == 409  # one at a time
    clock.forward(300)
    r = submit(w)
    assert r.status_code == 409 and page(w)["replacement"] is None
    assert publish(w, first(w)).status_code == 200


def test_the_owner_withdraws_an_unused_permission_with_a_reason(w):
    open_uploads(w)
    accept_all(w["alice"], w["X"])
    assert withdraw(w).status_code == 404  # none yet
    assert permit(w).status_code == 201
    assert withdraw(w, reason=" ").status_code == 422
    assert withdraw(w, who="gina").status_code == 403 and withdraw(w, who="bob").status_code == 404
    assert page(w)["can_upload"] is True
    assert withdraw(w).status_code == 200
    assert notices(w["sam"])[0]["kind"] == "replacement_withdrawn"
    assert submit(w).status_code == 409 and publish(w, first(w)).status_code == 200


def test_removing_the_student_withdraws_it(w):
    open_uploads(w)
    assert w["alice"].post(f"/assessments/{aid(w)}/students", json={"students": [{"roll_no": "R001"}]}).status_code == 200
    assert permit(w).status_code == 201
    assert remove(w).status_code == 200
    assert notices(w["sam"])[0]["details"] == {"submitted": True, "replacement_withdrawn": True}
    assert submit(w).status_code == 409 and sheet(w, first(w))["replaced_by"] is None


# ---------- time lost ----------
@pytest.mark.parametrize("how", ["edit", "upload"])
def test_a_pause_moves_the_closing_time_and_keeps_the_first_sheet_unpublished(w, clock, how):
    accept_all(w["alice"], w["X"])
    assert permit(w).status_code == 201
    clock.forward(200)
    if how == "edit":
        assert edit(w, model_answer="A better model answer.").status_code == 200
    else:
        assert upload(w, "notes", b"More notes.").status_code == 201
    clock.forward(150)  # past the closing time
    assert page(w)["replacement"]["state"] == "paused" and page(w)["can_upload"] is False
    r = submit(w)
    assert r.status_code == 422 and "Your deadline will be moved" in r.json()["detail"]
    approve(w)
    assert page(w)["replacement"]["closes_at"] == (CLOSES + minutes(150)).isoformat() and page(w)["can_upload"]
    assert [n["kind"] for n in notices(w["sam"])] == ["replacement_resumed", "replacement_paused", "replacement_permitted"]
    assert rows("submission.replacement_resumed") == [
        {"closes_at": {"from": CLOSES.isoformat(), "to": (CLOSES + minutes(150)).isoformat()}}]
    assert publish(w, first(w)).status_code == 409 and submit(w).status_code == 201


def test_hidden_questions_stop_the_time_too(w, clock):
    show_questions(w)
    assert permit(w).status_code == 201
    assert hide(w).status_code == 200
    clock.forward(330)
    assert page(w)["replacement"]["state"] == "paused" and page(w)["replacement"]["hidden"] is True
    assert "while the questions are hidden" in submit(w).json()["detail"]
    approve(w)
    assert page(w)["can_upload"] is False  # still hidden
    show_questions(w)
    assert page(w)["replacement"]["closes_at"] == (CLOSES + minutes(330)).isoformat() and submit(w).status_code == 201


# ---------- with a correction of the instructions ----------
def test_a_correction_lets_those_who_answered_send_a_new_sheet(world, clock):
    w = without_sheets(world)
    assert access(w["alice"], aid(w), student_uploads_open=True, instructions="Answer any two.").status_code == 200
    assert submit(w).status_code == 201
    new_student(w, "R010", "nia@example.test")  # answered on paper: not from the instructions on the page
    assert faculty_upload(w, roll="R010").status_code == 201
    new_student(w, "R012", "ola@example.test")  # has not answered

    missing = w["alice"].post(f"/assessments/{aid(w)}/instructions/corrections", json={"instructions": "All.", "reason": REASON})
    assert missing.status_code == 422  # the owner must decide
    before = fingerprint("assessments", "student_notices", "replacement_permissions")
    assert correct(w, until=START.isoformat()).status_code == 422
    assert fingerprint("assessments", "student_notices", "replacement_permissions") == before

    r = correct(w, until=CLOSES.isoformat())
    assert r.status_code == 200
    assert r.json()["replacements"] == {"permitted": ["R001"], "already_permitted": [], "published_before": []}
    assert [n["kind"] for n in notices(w["sam"])] == ["replacement_permitted", "instructions_corrected"]
    assert correct(w, "Again.", until=CLOSES.isoformat()).json()["replacements"]["already_permitted"] == ["R001"]
    assert submit(w, seed=43).status_code == 201
    tasks = [sheet(w, s["id"])["task"]["instructions"] for s in page(w)["submissions"]]
    assert tasks == ["Answer any two.", "Again."]


def test_a_correction_names_students_whose_result_was_published_before(world, clock):
    w = without_sheets(world)
    assert access(w["alice"], aid(w), student_uploads_open=True, instructions="Answer any two.").status_code == 200
    sid = submit(w).json()["submission_id"]
    mark(w, sid)
    assert publish(w, sid).status_code == 200
    assert w["alice"].post(f"/submissions/{sid}/unpublish", json={"reason": "Wrong instructions", "message": "Your result is being checked again."}).status_code == 200
    r = correct(w, until=CLOSES.isoformat())
    assert r.json()["replacements"] == {"permitted": [], "already_permitted": [], "published_before": ["R001"]}
    assert page(w)["can_upload"] is False


# ---------- sheets from before permissions ----------
def test_two_unlinked_sheets_are_not_guessed_about_but_only_one_is_published(w):
    accept_all(w["alice"], w["X"])
    with new_session() as db:  # as the previous version stored a second sheet
        sam = db.query(m.Student).filter_by(roll_key="r001").one()
        other = m.Submission(assessment_id=uuid.UUID(aid(w)), student_id=sam.id, filename="b.png", file_sha256="0" * 64,
                             storage_path="none", status="FINAL")
        db.add(other)
        db.flush()
        db.add(m.AssessmentResult(submission_id=other.id, max_total=2, final_total=1, status="FINAL", published=True))
        db.commit()
        other_id = str(other.id)
    assert sheet(w, first(w))["replaced_by"] is None and sheet(w, other_id)["replaces"] is None
    r = publish(w, first(w))
    assert r.status_code == 409 and "another answer sheet of this student is published" in r.json()["detail"]
    assert w["alice"].post(f"/submissions/{other_id}/unpublish", json={"reason": "The wrong sheet", "message": "Your result is being checked again."}).status_code == 200
    assert publish(w, first(w)).status_code == 200


# ---------- at the same moment ----------
def _use(w, seed):
    """Sam's upload, in a transaction of the test."""
    def upload(db):
        user = db.get(m.User, w["ids"]["sam"])
        a, student = student_portal.assigned_assessment(db, user, uuid.UUID(aid(w)))
        student_portal.student_upload(db, a, student, user, filename="mine.png", content=png(seed))
    return upload


def test_two_replacements_at_once_use_the_permission_once(w):
    open_uploads(w)
    assert permit(w).status_code == 201
    r = _second_waits_for_first(_use(w, 72), lambda: submit(w, seed=73))
    assert r.status_code == 409 and len(page(w)["submissions"]) == 2


def test_publishing_that_waited_for_a_replacement_is_refused(w):
    accept_all(w["alice"], w["X"])
    assert permit(w).status_code == 201
    r = _second_waits_for_first(_use(w, 72), lambda: publish(w, first(w)))
    assert r.status_code == 409 and "was replaced" in r.json()["detail"]


def test_a_permission_that_waited_for_publishing_is_refused(w):
    accept_all(w["alice"], w["X"])
    r = _second_waits_for_first(
        lambda db: review_service.publish_result(db, uuid.UUID(first(w)), reviewer=Actor("Alice", w["ids"]["alice"])), lambda: permit(w))
    assert r.status_code == 409 and "published" in r.json()["detail"]


def test_an_upload_that_waited_for_a_withdrawal_is_refused(w):
    open_uploads(w)
    assert permit(w).status_code == 201
    r = _second_waits_for_first(
        lambda db: replacements.withdraw(db, db.get(m.Assessment, uuid.UUID(aid(w))), Actor("Alice"), "R001", REASON), lambda: submit(w))
    assert r.status_code == 409 and len(page(w)["submissions"]) == 1


# ---------- a review and a new sheet at the same moment ----------
def _new_sheet(db, w):
    student = db.query(m.Student).filter_by(roll_key="r001").one()
    user = db.get(m.User, student.user_id)
    submission_service.upload_submission(db, db.get(m.Assessment, uuid.UUID(aid(w))), roll_no="R001", student_name="Sam",
                                         filename="new.png", content=png(77), actor=Actor(user.name, user.id),
                                         submitted_by=user.id, answers_current_questions=True)


def test_accepting_waits_for_a_new_sheet_and_is_refused_on_the_replaced_one(w):
    assert permit(w).status_code == 201
    before = fingerprint("human_reviews", "assessment_results")
    r = _second_waits_for_first(lambda db: _new_sheet(db, w), lambda: w["alice"].post(
        f"/responses/{w['X']['responses'][0]}/review", json={"action": "ACCEPT"}))
    assert r.status_code == 409 and "replaced by a newer one" in r.json()["detail"], r.text
    assert fingerprint("human_reviews", "assessment_results") == before


def test_a_new_sheet_waits_for_a_review_that_stays_with_the_first_sheet(w):
    open_uploads(w)
    assert permit(w).status_code == 201
    rid = uuid.UUID(w["X"]["responses"][0])
    r = _second_waits_for_first(lambda db: review_service.record_review(db, rid, reviewer="Alice", action="ACCEPT", final_marks=None),
                                lambda: submit(w, seed=78))
    assert r.status_code == 201, r.text
    assert sheet(w, first(w))["replaced_by"] and not sheet(w, first(w))["result"]["published"]
    with new_session() as db:
        assert [h.response_id for h in db.query(m.HumanReview)] == [rid]
