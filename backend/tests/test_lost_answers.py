"""An answer that was once recorded is never lost, merged into another question, or silently replaced.

The bug: reading a sheet deleted every stored answer first, then wrote one answer per question approved at that
moment. Reading while a question waited for re-approval therefore dropped its answer (a faculty correction
included) and put its text into the answer before it; an OCR failure during a second read committed the deletion; and
nothing read the dropped answer again after approval, so a result could be published without it.

Every test runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is the one of
test_assessment_access: Alice owns X with the approved questions Q1a (4 marks) and Q1b (2 marks). Races that need real
row locks are in test_evaluation_concurrency_postgres.py. Made-up people only."""
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app import cli
from backend.app.api import students as students_api
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import audit, ocr_service, submission_service as subs
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import GOOD_SHEET, FakeOCR, png
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_student_portal import new_student, open_x, upload

Q1A, Q1B = "The client sends SYN to the server.", "The sliding window limits unacknowledged data"
Q1C = "Port 443 is used by HTTPS."
SHEET_WITH_C = f"{GOOD_SHEET}\nQ1(c) {Q1C}"
CORRECTED = "Corrected by faculty: SYN, SYN-ACK, ACK."


class HookedOCR(FakeOCR):
    """Runs `during()` once, while the sheet is being read."""
    def __init__(self, text=GOOD_SHEET, during=None):
        super().__init__(text)
        self.during, self.calls = during, 0

    def extract(self, image_bytes):
        self.calls += 1
        if self.during and self.calls == 1:
            self.during()
        return super().extract(image_bytes)


class BrokenOCR:
    def __init__(self, error):
        self.error = error

    def extract(self, image_bytes):
        raise self.error


def use_ocr(ocr):
    ocr = FakeOCR(ocr) if isinstance(ocr, str) else ocr
    ocr_service.set_ocr_backend(ocr)
    ocr_service.clear_ocr_cache()
    return ocr


def aid(w):
    return w["X"]["id"]


def new_sheet(w, roll="R060", seed=33):
    r = w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": roll, "student_name": "P"},
                        files={"file": ("s.png", png(seed))})
    assert r.status_code == 201, r.text
    return r.json()["submission_id"]


def process(w, sid, **params):
    return w["alice"].post(f"/submissions/{sid}/process", params={"sync": "true", **params})


def view(w, sid):
    return w["alice"].get(f"/submissions/{sid}").json()


def answers(w, sid):
    return {r["subquestion"]: r["student_text"] for r in view(w, sid)["responses"]}


def answer(w, sid, full_id):
    return next(r for r in view(w, sid)["responses"] if r["subquestion"] == full_id)


def edit(w, full_id="Q1a", **body):
    """Any edit of a question withdraws its approval until the owner approves the assessment again."""
    item = next(x for x in w["alice"].get(f"/assessments/{aid(w)}").json()["items"] if x["full_id"] == full_id)
    r = w["alice"].request("PATCH", f"/assessments/{aid(w)}/subquestions/{item['id']}",
                           json=body or {"model_answer": "A better model answer."})
    assert r.status_code == 200, r.text


def approve(w):
    r = w["alice"].post(f"/assessments/{aid(w)}/approve")
    assert r.status_code == 200, r.text
    return r.json()


def add_question(w, full_id="Q1c", approved=False):
    """A question that has no model answer yet, so it cannot be approved. `approved` stores it as already approved, for
    tests that start from a published result, where editing questions may be refused."""
    with new_session() as db:
        q = db.query(m.Question).filter_by(assessment_id=uuid.UUID(aid(w))).first()
        db.add(m.SubQuestion(question_id=q.id, key=full_id[-1], full_id=full_id, text="Name the HTTPS port.", max_marks=3,
                             approved=approved))
        db.commit()


def approve_question_c(w):
    edit(w, "Q1c", model_answer="Port 443.", criteria=[{"code": "C1", "description": "Names port 443", "max_marks": 3}])
    approve(w)


def correct(w, sid, full_id="Q1a", text=CORRECTED):
    r = w["alice"].request("PATCH", f"/responses/{answer(w, sid, full_id)['id']}/text", json={"text": text})
    assert r.status_code == 200, r.text


def evaluate(w, sid):
    assert w["alice"].post(f"/submissions/{sid}/confirm-ocr").status_code == 200
    assert w["alice"].post(f"/submissions/{sid}/evaluate", params={"sync": "true"}).status_code == 202


def accept(w, sid):
    for r in view(w, sid)["responses"]:
        if r["final_marks"] is None:
            assert w["alice"].post(f"/responses/{r['id']}/review", json={"action": "ACCEPT"}).status_code == 200


def decide_again(w, sid, full_id="Q1a"):
    """A person confirms the marks after a text changed."""
    r = next(r for r in view(w, sid)["responses"] if r["subquestion"] == full_id)
    body = {"action": "MODIFY", "final_marks": r["final_marks"], "comment": "Checked again: the same marks"}
    assert w["alice"].post(f"/responses/{r['id']}/review", json=body).status_code == 200


def publish(w, sid):
    return w["alice"].post(f"/submissions/{sid}/publish")


def stored(sid, only=None):
    """Everything recorded about a sheet's answers, straight from the database: answers, evaluations, proposed marks,
    reviews and the stored file. `only` limits it to some response ids."""
    with new_session() as db:
        rows = [r for r in db.query(m.StudentResponse).filter_by(submission_id=uuid.UUID(sid)) if not only or r.id in only]
        ids = [r.id for r in rows]
        plans = db.query(m.EvaluationPlan).filter(m.EvaluationPlan.response_id.in_(ids)).all()
        return {
            "answers": sorted((str(r.id), r.text, r.detected, r.extraction_edited, r.ocr_confidence) for r in rows),
            "evaluations": sorted((str(p.id), p.status, p.superseded) for p in plans),
            "scores": sorted((str(s.id), s.awarded, s.max_marks) for s in db.query(m.CriterionScore)
                             .filter(m.CriterionScore.response_id.in_(ids))),
            "reviews": sorted((str(h.id), h.action, h.final_marks) for h in db.query(m.HumanReview)
                              .filter(m.HumanReview.response_id.in_(ids))),
            "file": db.get(m.Submission, uuid.UUID(sid)).file_sha256,
        }


def ids_of(sid):
    with new_session() as db:
        return {r.id for r in db.query(m.StudentResponse).filter_by(submission_id=uuid.UUID(sid))}


def result(sid):
    with new_session() as db:
        r = db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(sid)).one_or_none()
        return r and (r.ai_total, r.final_total, r.max_total, r.status, r.published)


def audit_rows(sid, action):
    with new_session() as db:
        return [a.payload for a in db.query(m.AuditLog).filter_by(entity_id=sid, action=action)]


# ---------------------------------------------------------------- a read that fails
@pytest.mark.parametrize("error", [ocr_service.OCRUnavailableError("OCR is down"), ocr_service.InvalidImageError("bad page"),
                                   ValueError("bad pdf"), RuntimeError("crash")], ids=lambda e: type(e).__name__)
def test_a_second_read_that_fails_keeps_every_earlier_answer(world, error):
    sid = world["X"]["submission"]  # evaluated, not reviewed
    before, totals = stored(sid), result(sid)
    assert before["answers"] and before["scores"]
    use_ocr(BrokenOCR(error))

    assert process(world, sid, force="true").status_code == 202

    assert view(world, sid)["status"] == "FAILED" and view(world, sid)["error"]
    assert stored(sid) == before and result(sid) == totals


def test_a_read_that_fails_on_a_later_page_keeps_every_earlier_answer(world, monkeypatch):
    sid = world["X"]["submission"]
    before = stored(sid)
    monkeypatch.setattr(subs, "_pages", lambda sub, content: [png(1), png(2)])

    class SecondPageFails(HookedOCR):
        def extract(self, image_bytes):
            if self.calls == 1:
                raise ocr_service.OCRUnavailableError("OCR stopped")
            return super().extract(image_bytes)
    use_ocr(SecondPageFails())

    process(world, sid, force="true")

    assert view(world, sid)["status"] == "FAILED" and stored(sid) == before


def test_retry_after_a_failed_second_read_keeps_the_answers_and_the_correction(world):
    sid = new_sheet(world)
    process(world, sid)
    correct(world, sid)
    before = stored(sid)
    use_ocr(BrokenOCR(ocr_service.OCRUnavailableError("OCR is down")))
    process(world, sid, force="true")
    use_ocr(GOOD_SHEET)

    assert process(world, sid, force="true").status_code == 202  # what the page's Retry button sends

    assert view(world, sid)["status"] == "NEEDS_REVIEW" and stored(sid) == before


# ---------------------------------------------------------------- reading while a question waits for approval
@pytest.mark.parametrize("params", [{}, {"force": "true"}], ids=["unforced", "force"])
def test_a_new_sheet_is_not_read_while_a_question_waits_for_approval(world, params):
    sid = new_sheet(world)
    edit(world)

    r = process(world, sid, **params)

    assert r.status_code == 409 and "approv" in r.json()["detail"], r.text
    v = view(world, sid)
    assert v["status"] == "UPLOADED" and v["responses"] == []
    approve(world)
    assert process(world, sid).status_code == 202
    assert set(answers(world, sid)) == {"Q1a", "Q1b"}
    assert answers(world, sid)["Q1a"].startswith(Q1A) and answers(world, sid)["Q1b"].startswith(Q1B)


def test_a_recorded_answer_survives_a_forced_read_during_reapproval(world):
    sid = new_sheet(world)
    process(world, sid)
    correct(world, sid)
    before = stored(sid)
    edit(world)

    r = process(world, sid, force="true")

    assert r.status_code == 409 and "approv" in r.json()["detail"], r.text
    assert view(world, sid)["status"] == "NEEDS_REVIEW" and stored(sid) == before


@pytest.mark.parametrize("already_read", [False, True], ids=["first-read", "second-read"])
def test_approval_withdrawn_while_the_sheet_is_read_stores_nothing(world, already_read):
    sid = new_sheet(world)
    if already_read:
        process(world, sid)
        correct(world, sid)
    before = stored(sid)
    use_ocr(HookedOCR(during=lambda: edit(world)))

    process(world, sid, force="true")

    v = view(world, sid)
    assert v["status"] == "FAILED" and "approv" in v["error"]
    assert stored(sid) == before
    approve(world)
    use_ocr(GOOD_SHEET)
    assert process(world, sid, force="true").status_code == 202
    assert set(answers(world, sid)) == {"Q1a", "Q1b"}
    assert answers(world, sid)["Q1a"].startswith(CORRECTED if already_read else Q1A)


def test_approval_withdrawn_between_the_claim_and_the_read_stores_nothing(world):
    sid = new_sheet(world)
    with new_session() as db:
        assert subs.claim_processing(db, uuid.UUID(sid)) is True
        db.commit()
    edit(world)
    with new_session() as db:
        subs.run_claimed_processing(db, uuid.UUID(sid))
        db.commit()

    assert answers(world, sid) == {} and view(world, sid)["status"] == "FAILED"


def test_a_question_approved_while_the_sheet_is_read_is_stored_too(world):
    add_question(world)
    approve(world)
    sid = new_sheet(world)
    use_ocr(HookedOCR(SHEET_WITH_C, during=lambda: approve_question_c(world)))

    process(world, sid)

    assert set(answers(world, sid)) == {"Q1a", "Q1b", "Q1c"} and answers(world, sid)["Q1c"] == Q1C


def test_a_student_upload_during_reapproval_is_received_and_read_later(world, monkeypatch):
    """The owner edits a question after the upload was checked and before its reading is claimed."""
    open_x(world)
    student = new_student(world, "R061", "nora@example.test")
    original = students_api.portal.student_upload

    def upload_then_edit(db, assessment, *a, **kw):
        out = original(db, assessment, *a, **kw)
        assessment.status = "DRAFT"
        return out
    monkeypatch.setattr(students_api.portal, "student_upload", upload_then_edit)

    r = upload(student, aid(world))

    assert r.status_code == 201, r.text
    sid = r.json()["submission_id"]
    assert view(world, sid)["status"] == "UPLOADED"
    approve(world)
    assert process(world, sid).status_code == 202 and set(answers(world, sid)) == {"Q1a", "Q1b"}


# ---------------------------------------------------------------- text never moves to another question
def test_text_of_an_unapproved_question_is_not_merged_into_another_answer(world):
    add_question(world)
    assert [i["full_id"] for i in approve(world)["issues"]] == ["Q1c"]  # reported to faculty, not approved
    use_ocr(SHEET_WITH_C)
    sid = new_sheet(world)

    process(world, sid)

    got = answers(world, sid)
    assert set(got) == {"Q1a", "Q1b"}  # not part of the assessed paper: no answer, no marks
    assert Q1C not in got["Q1b"] and got["Q1b"].endswith("flow control.")
    assert audit_rows(sid, "submission.extracted")[-1]["not_approved"] == ["Q1c"]


def test_a_sheet_without_any_marker_goes_to_an_approved_question(world):
    edit(world, "Q1a", text="")  # Q1a cannot be approved again without its text
    approve(world)
    use_ocr("The sliding window gives flow control.")
    sid = new_sheet(world)

    process(world, sid)

    r = answer(world, sid, "Q1b")
    assert r["student_text"] == "The sliding window gives flow control." and r["needs_review"]


# ---------------------------------------------------------------- newly approved questions
def test_a_newly_approved_question_is_added_and_nothing_else_changes(world):
    use_ocr(SHEET_WITH_C)
    sid = new_sheet(world)
    process(world, sid)
    correct(world, sid)
    evaluate(world, sid)
    accept(world, sid)
    known, before = ids_of(sid), stored(sid)
    assert result(sid)[1:4] == (6.0, 6.0, "FINAL")
    add_question(world)
    approve_question_c(world)
    missing = view(world, sid).get("missing_answers")

    assert process(world, sid).status_code == 202  # not forced: only adds

    assert answers(world, sid).get("Q1c") == Q1C
    assert (missing, view(world, sid)["missing_answers"]) == (["Q1c"], [])
    assert stored(sid, only=known) == before  # answers, evaluations, proposed marks and reviews
    assert answer(world, sid, "Q1b")["review_reasons"] == [  # it held Q1c's text too, under a number no question had then
        "LOW_OVERALL_CONFIDENCE", "RESPONSE_FLAGGED_AT_EXTRACTION", "UNCERTAIN_QUESTION_MAPPING", "SHEET_READS_DIFFERENTLY"]
    _, final, maximum, status, published = result(sid)
    assert (final, maximum, status, published) == (None, 9.0, "UNDER_REVIEW", False)
    evaluate(world, sid)
    accept(world, sid)
    assert stored(sid, only=known) == before
    assert publish(world, sid).status_code == 200 and result(sid)[1:] == (9.0, 9.0, "FINAL", True)


def test_repeated_requests_change_nothing(world):
    use_ocr(SHEET_WITH_C)
    sid = new_sheet(world)
    process(world, sid)
    add_question(world)
    approve_question_c(world)
    process(world, sid)
    before, ocr = stored(sid), use_ocr(HookedOCR(SHEET_WITH_C))

    for _ in range(3):
        assert process(world, sid).status_code == 202

    assert stored(sid) == before and ocr.calls == 0 and len(audit_rows(sid, "submission.extracted")) == 2


def test_adding_an_answer_that_fails_keeps_reviews_and_can_be_retried(world):
    sid = world["X"]["submission"]
    accept(world, sid)
    before = stored(sid)
    known = ids_of(sid)
    add_question(world)
    approve_question_c(world)
    use_ocr(BrokenOCR(ocr_service.OCRUnavailableError("OCR is down")))
    process(world, sid)
    assert view(world, sid)["status"] == "FAILED" and stored(sid) == before
    use_ocr(SHEET_WITH_C)

    r = process(world, sid, force="true")  # the page's Retry button

    assert r.status_code == 202, r.text
    assert stored(sid, only=known) == before and answers(world, sid)["Q1c"] == Q1C


def test_an_earlier_merged_answer_is_kept_and_flagged_when_the_missing_one_is_added(world):
    """What sheets damaged before this fix look like: Q1a has no answer and its text sits in Q1b's."""
    sid = new_sheet(world)
    process(world, sid)
    with new_session() as db:
        rows = {db.get(m.SubQuestion, r.subquestion_id).full_id: r
                for r in db.query(m.StudentResponse).filter_by(submission_id=uuid.UUID(sid))}
        rows["Q1b"].text = f"{rows['Q1a'].text}\n{rows['Q1b'].text}"
        merged = rows["Q1b"].text
        db.delete(rows["Q1a"])
        db.commit()

    for _ in range(2):
        process(world, sid)

    assert answers(world, sid).get("Q1a", "").startswith(Q1A) and answers(world, sid)["Q1b"] == merged
    b = answer(world, sid, "Q1b")
    assert b["needs_review"] and b["review_reasons"].count("SHEET_READS_DIFFERENTLY") == 1


# ---------------------------------------------------------------- a forced second read
def test_a_forced_read_never_replaces_a_faculty_correction(world):
    sid = new_sheet(world)
    process(world, sid)
    correct(world, sid)
    corrected_id = answer(world, sid, "Q1a")["id"]

    assert process(world, sid, force="true").status_code == 202

    a = answer(world, sid, "Q1a")
    assert (a["id"], a["student_text"], a["extraction_edited"]) == (corrected_id, CORRECTED, True)


@pytest.mark.parametrize("sheet", ["", GOOD_SHEET.split("\n")[1]], ids=["nothing-read", "one-answer-read"])
def test_a_forced_read_that_finds_less_keeps_the_earlier_answer(world, sheet):
    sid = new_sheet(world)
    process(world, sid)
    before = answers(world, sid)
    use_ocr(sheet)

    process(world, sid, force="true")

    a = answer(world, sid, "Q1a")
    assert answers(world, sid) == before
    assert a["needs_review"] and "EARLIER_ANSWER_KEPT" in a["review_reasons"]


def test_a_forced_read_records_what_it_replaced(world):
    sid = world["X"]["submission"]
    before = answers(world, sid)
    use_ocr("Q1(a) Another reading.\nQ1(b) Yet another reading.")

    process(world, sid, force="true")

    assert answers(world, sid) == {"Q1a": "Another reading.", "Q1b": "Yet another reading."}
    replaced = audit_rows(sid, "submission.answers_replaced")
    assert [{x["subquestion"]: x["text"] for x in p["answers"]} for p in replaced] == [before]
    assert {x["subquestion"]: x["ai_marks"] for x in replaced[0]["answers"]} == {"Q1a": 4.0, "Q1b": 2.0}
    assert result(sid)[:2] == (None, None)  # the marks belonged to the replaced text


def test_an_empty_sheet_stores_empty_answers_once_and_later_text_fills_them(world):
    use_ocr("")
    sid = new_sheet(world)
    process(world, sid)
    assert answers(world, sid) == {"Q1a": "", "Q1b": ""}
    assert all(r["review_reasons"] == ["ANSWER_NOT_FOUND", "PAGE_BLANK:1"] for r in view(world, sid)["responses"])
    blank = stored(sid)
    process(world, sid)
    assert stored(sid) == blank
    use_ocr(GOOD_SHEET)

    process(world, sid, force="true")

    assert answers(world, sid)["Q1a"].startswith(Q1A) and answers(world, sid)["Q1b"].startswith(Q1B)


def test_adding_answers_fills_an_empty_one_but_never_a_reviewed_one(world):
    use_ocr("")
    sid = new_sheet(world)
    process(world, sid)
    r = world["alice"].post(f"/responses/{answer(world, sid, 'Q1a')['id']}/review",
                            json={"action": "MODIFY", "final_marks": 0, "comment": "Left blank"})
    assert r.status_code == 200, r.text
    reviewed = {uuid.UUID(answer(world, sid, "Q1a")["id"])}
    before = stored(sid, only=reviewed)
    add_question(world)
    approve_question_c(world)
    use_ocr(SHEET_WITH_C)

    assert process(world, sid).status_code == 202

    assert stored(sid, only=reviewed) == before and len(before["reviews"]) == 1
    assert answer(world, sid, "Q1a")["review_reasons"][-1] == "SHEET_READS_DIFFERENTLY"
    assert answers(world, sid)["Q1b"].startswith(Q1B) and answers(world, sid)["Q1c"] == Q1C


# ---------------------------------------------------------------- interruption
def test_a_run_interrupted_after_writing_its_answers_leaves_the_earlier_ones(world, monkeypatch):
    sid = world["X"]["submission"]
    before, totals = stored(sid), result(sid)
    original = audit.log

    def crash_before_commit(db, actor, action, *a, **kw):
        if action == "submission.extracted":
            raise RuntimeError("the process stopped")
        return original(db, actor, action, *a, **kw)
    monkeypatch.setattr(audit, "log", crash_before_commit)
    use_ocr("Q1(a) Another reading.\nQ1(b) Yet another reading.")

    process(world, sid, force="true")

    assert view(world, sid)["status"] == "FAILED" and stored(sid) == before and result(sid) == totals


def test_a_killed_process_and_a_restart_keep_the_answers(world):
    sid = new_sheet(world)
    process(world, sid)
    correct(world, sid)
    before = stored(sid)
    with new_session() as db:
        assert subs.claim_processing(db, uuid.UUID(sid), force=True) is True
        db.commit()
    with new_session() as db:  # everything written, never committed: the session just ends
        subs.run_claimed_processing(db, uuid.UUID(sid))
    assert stored(sid) == before and view(world, sid)["status"] == "PROCESSING"

    with TestClient(app):  # startup
        pass

    assert view(world, sid)["status"] == "FAILED" and stored(sid) == before
    assert process(world, sid, force="true").status_code == 202  # Retry
    assert stored(sid) == before and view(world, sid)["status"] == "NEEDS_REVIEW"


def test_a_run_that_lost_its_claim_stores_nothing(world):
    """Its sheet was released and read again meanwhile (e.g. after a restart); the late run must not write over it."""
    sid = new_sheet(world)
    with new_session() as db:
        subs.claim_processing(db, uuid.UUID(sid))
        db.commit()

    def another_run_finishes():
        subs.release_interrupted_processing(new_session)
        use_ocr(GOOD_SHEET)
        assert process(world, sid).status_code == 202
        correct(world, sid)
    with new_session() as db, pytest.raises(subs.SubmissionError):
        subs.run_claimed_processing(db, uuid.UUID(sid), ocr_fn=HookedOCR("Q1(a) Late.\nQ1(b) Late.",
                                                                          during=another_run_finishes).extract)

    assert answers(world, sid)["Q1a"] == CORRECTED and answers(world, sid)["Q1b"].startswith(Q1B)
    assert view(world, sid)["status"] == "NEEDS_REVIEW"


# ---------------------------------------------------------------- publishing
def test_a_result_is_not_published_while_an_approved_question_was_never_read(world):
    sid = world["X"]["submission"]
    accept(world, sid)
    add_question(world)
    approve_question_c(world)
    before = stored(sid), result(sid)

    r = publish(world, sid)

    assert r.status_code == 409 and "Q1c" in r.json()["detail"], r.text
    assert (stored(sid), result(sid)) == before


def test_a_result_is_not_published_with_marks_for_an_unapproved_question(world):
    sid = world["X"]["submission"]
    accept(world, sid)
    edit(world)

    r = publish(world, sid)

    assert r.status_code == 409 and "Q1a" in r.json()["detail"] and "approv" in r.json()["detail"], r.text
    assert result(sid)[4] is False
    approve(world)
    r = publish(world, sid)
    assert r.status_code == 409 and "Q1a (model answer)" in r.json()["detail"], r.text  # the marks were for the earlier one
    decide_again(world, sid)
    assert publish(world, sid).status_code == 200


def test_a_published_result_is_never_changed_by_a_newly_approved_question(world):
    sid = world["X"]["submission"]
    accept(world, sid)
    assert publish(world, sid).status_code == 200
    seen, before = world["sam"].get("/students/me/results").json(), (stored(sid), result(sid))
    add_question(world, approved=True)
    ocr = use_ocr(HookedOCR(SHEET_WITH_C))

    for params in ({}, {"force": "true"}):
        r = process(world, sid, **params)
        assert r.status_code == 409 and "published" in r.json()["detail"], r.text

    assert ocr.calls == 0 and (stored(sid), result(sid)) == before
    assert world["sam"].get("/students/me/results").json() == seen


# ---------------------------------------------------------------- finding sheets that already lost an answer
def test_the_dashboard_and_the_command_name_sheets_with_missing_answers(world, capsys):
    sid = world["X"]["submission"]
    accept(world, sid)
    publish(world, sid)
    assert cli.main(["check-answers"]) == 0
    assert "0 of 2 sheets" in capsys.readouterr().out
    add_question(world, approved=True)
    before = stored(sid), result(sid)

    assert cli.main(["check-answers"]) == 0

    out = capsys.readouterr().out
    assert "1 of 2 sheets" in out and sid in out and "Q1c" in out and "published" in out
    assert "R001" not in out and "Student" not in out  # ids only, no student details
    assert (stored(sid), result(sid)) == before
    listed = world["alice"].get(f"/assessments/{aid(world)}/dashboard").json()["submissions"]
    assert {s["id"]: s["missing_answers"] for s in listed}[sid] == ["Q1c"]
