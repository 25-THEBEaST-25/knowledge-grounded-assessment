"""Published assessment content is locked (services/content_lock.py): what students were shown must not change.

Uses the world of test_assessment_access: Alice owns X, Gina and Pat grade it, Sam is its student. X is published in
one of two ways: a result is published, or its approved questions are shown to students. Runs on SQLite, and on
PostgreSQL when configured. Made-up people only."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import content_lock, materials_service, review_service, submission_service
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import MODEL_ANSWERS, QUESTION_PAPER, REFERENCE, RUBRIC, png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401
from backend.tests.test_student_portal import access
from backend.tests.test_student_portal import upload as student_upload

NEW_PAPER = b"Q1(a) Explain UDP. [10 marks]\nQ1(b) State the purpose of DNS. [5 marks]\n"
NEW_RUBRIC = b"Q1(a)\n- Something else entirely (4 marks)\n"
INSTRUCTIONS = "Answer all questions."


def aid(w):
    return w["X"]["id"]


def show_questions(w, **extra):
    r = access(w["alice"], aid(w), questions_visible=True, **extra)
    assert r.status_code == 200, r.text


def publish_result(w):
    accept_all(w["alice"], w["X"])
    assert w["alice"].post(f"/submissions/{w['X']['submission']}/publish").status_code == 200


def unpublish_result(w):
    r = w["alice"].post(f"/submissions/{w['X']['submission']}/unpublish",
                        json={"reason": "wrong question text", "message": "Your result is being checked again."})
    assert r.status_code == 200, r.text


def edit(w, who="alice", item="Q1a", **body):
    sq = next(i for i in items(w) if i["full_id"] == item)["id"]
    return w[who].request("PATCH", f"/assessments/{aid(w)}/subquestions/{sq}", json=body)


def upload(w, kind, content, who="alice", name="new.txt"):
    return w[who].post(f"/assessments/{aid(w)}/documents", data={"kind": kind}, files={"file": (name, content)})


def items(w):
    return w["alice"].get(f"/assessments/{aid(w)}").json()["items"]


def student_view(w):
    detail = w["sam"].get(f"/students/me/assessments/{aid(w)}").json()
    return {"results": w["sam"].get("/students/me/results").json(), "questions": detail["questions"],
            "instructions": detail["instructions"]}


def stored(w) -> dict:
    """Every row a content change could touch, and everything that must survive it."""
    def rows(db, table, *cols):
        return sorted(tuple(str(getattr(r, c)) for c in cols) for r in db.query(table))
    with new_session() as db:
        a = db.get(m.Assessment, uuid.UUID(aid(w)))
        return {
            "assessment": (a.status, a.instructions, a.questions_visible),
            "questions": rows(db, m.Question, "id", "qid", "text", "approved"),
            "subquestions": rows(db, m.SubQuestion, "id", "full_id", "text", "max_marks", "approved"),
            "answers": rows(db, m.ModelAnswer, "id", "text", "version", "approved"),
            "criteria": rows(db, m.RubricCriterion, "id", "code", "description", "max_marks"),
            "documents": rows(db, m.Document, "id", "kind", "sha256", "version"),
            **grading(db), "audit": db.query(m.AuditLog).count()}


def grading(db) -> dict:
    def rows(table, *cols):
        return sorted(tuple(str(getattr(r, c)) for c in cols) for r in db.query(table))
    return {"submissions": rows(m.Submission, "id", "status", "file_sha256", "ocr_review_confirmed"),
            "responses": rows(m.StudentResponse, "id", "subquestion_id", "text"),
            "scores": rows(m.CriterionScore, "id", "criterion_id", "awarded", "max_marks"),
            "reviews": rows(m.HumanReview, "id", "action", "ai_marks", "final_marks", "comment"),
            "results": rows(m.AssessmentResult, "id", "status", "ai_total", "final_total", "max_total", "published")}


def graded():
    with new_session() as db:
        return grading(db)


def locked(r):
    assert r.status_code == 409, (r.status_code, r.text)
    assert r.json()["detail"].startswith("This assessment is published ("), r.text
    assert "To correct it, first" in r.json()["detail"] or "students have answered" in r.json()["detail"]


@pytest.fixture(params=["result published", "questions shown", "both"])
def published(world, request):
    assert access(world["alice"], aid(world), instructions=INSTRUCTIONS).status_code == 200
    if request.param != "questions shown":
        publish_result(world)
    if request.param != "result published":
        show_questions(world)
    return world


@pytest.fixture()
def with_result(world):
    publish_result(world)
    return world


@pytest.fixture()
def shown(world):
    show_questions(world)
    return world


def without_sheets(w) -> dict:
    """The same people with an approved assessment nobody has answered; Sam is on its roster."""
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "New"}).json()["id"]
    fresh = {**w, "X": {**w["X"], "id": a}}
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS), ("rubric", RUBRIC)):
        assert upload(fresh, kind, content).status_code == 201
    assert w["alice"].post(f"/assessments/{a}/approve").status_code == 200
    assert w["alice"].post(f"/assessments/{a}/students", json={"students": [{"roll_no": "R001"}]}).status_code == 200
    return fresh


def faculty_upload(w, seed=60, roll="R001"):
    return w["alice"].post(f"/assessments/{aid(w)}/submissions", data={"roll_no": roll, "student_name": "Student"},
                           files={"file": ("sheet.png", png(seed))})


# ---------- locked ----------
def test_question_content_cannot_change_by_any_route(published):
    w = published
    before, seen = stored(w), student_view(w)
    for r in (
        edit(w, text="A different question?"),
        edit(w, item="Q1b", text="A different part?"),
        edit(w, text=""),
        edit(w, max_marks=10),
        edit(w, model_answer="allowed alone, refused with the rest", text="Smuggled?"),
        upload(w, "question_paper", NEW_PAPER),
        upload(w, "pyq", NEW_PAPER),  # past papers set the question text too
        upload(w, "question_paper", QUESTION_PAPER + b"Q2 A new question. [5 marks]\n"),
        upload(w, "model_answer", MODEL_ANSWERS + b"Q9 An answer to a question that is not there.\n"),
        upload(w, "rubric", b"Q9\n- A criterion for a question that is not there (2 marks)\n"),
        access(w["alice"], aid(w), instructions="Answer any one question."),
        access(w["alice"], aid(w), instructions=""),
    ):
        locked(r)
        assert stored(w) == before
    assert student_view(w) == seen


def test_the_rubric_students_see_with_a_result_is_locked(world):
    """These answers were marked by hand, so no score points at the rubric and only this lock protects it."""
    w = world
    with new_session() as db:
        db.query(m.CriterionScore).delete()
        db.query(m.Evidence).delete()
        db.commit()
    for rid in w["X"]["responses"]:
        assert w["alice"].post(f"/responses/{rid}/review", json={
            "action": "MODIFY", "final_marks": 1, "comment": "by hand"}).status_code == 200
    assert w["alice"].post(f"/submissions/{w['X']['submission']}/publish").status_code == 200
    before, seen = stored(w), student_view(w)
    assert seen["results"][0]["questions"][0]["criteria"]
    locked(edit(w, criteria=[{"description": "Some new criterion", "max_marks": 4}]))
    locked(edit(w, criteria=[]))
    locked(upload(w, "rubric", NEW_RUBRIC))
    assert stored(w) == before and student_view(w) == seen


def test_accounts_without_the_right_get_no_further_than_before(published):
    w = published
    before = stored(w)
    for who, status in (("gina", 403), ("pat", 403), ("bob", 404), ("admin", 404), ("sam", 403)):
        assert edit(w, who, text="Mine now?").status_code == status, who
        assert upload(w, "question_paper", NEW_PAPER, who).status_code == status, who
    sq = items(w)[0]["id"]  # through another assessment's URL, by the owner of that one
    r = w["bob"].request("PATCH", f"/assessments/{w['Y']['id']}/subquestions/{sq}", json={"text": "?"})
    assert r.status_code == 404
    assert stored(w) == before


def test_new_material_or_an_approval_does_not_lift_the_lock(published):
    """Permitted material returns the assessment to DRAFT; the lock does not depend on that status."""
    w = published
    seen = student_view(w)
    assert upload(w, "notes", b"Some more notes about TCP.").status_code == 201
    assert edit(w, model_answer="A better model answer.").status_code == 200
    assert w["alice"].get(f"/assessments/{aid(w)}").json()["status"] == "DRAFT"
    locked(edit(w, text="Changed while in DRAFT?"))
    locked(upload(w, "question_paper", NEW_PAPER))
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200
    locked(edit(w, text="Changed after approval?"))
    assert student_view(w) == seen


def test_the_older_materials_routes_do_not_change_what_students_see(published):
    w = published
    before, seen = stored(w), student_view(w)
    r = w["alice"].post("/materials/ingest", data={"kind": "question_paper", "assessment_id": aid(w)},
                        files={"file": ("new.txt", NEW_PAPER)})
    assert r.status_code == 200, r.text
    r = w["alice"].post("/materials/approve", json={
        "assessment_id": aid(w), "document_type": "question_paper", "filename": "new.txt",
        "questions": [{"question_id": "Q1a", "question_text": "Explain UDP.", "model_answer": "UDP is…",
                       "source": "new.txt", "mapping_confidence": 1.0, "detected": True}]})
    assert r.status_code == 200, r.text
    after = stored(w)
    assert {**after, "audit": 0} == {**before, "audit": 0}
    assert student_view(w) == seen


def test_showing_questions_does_not_gain_new_ones(shown):
    """A question that was never approved, for want of a model answer, is not in the students' list. Its first model
    answer would put it there at the next approval."""
    w = shown
    with new_session() as db:
        q = m.Question(assessment_id=uuid.UUID(aid(w)), qid="Q2")
        q.subquestions = [m.SubQuestion(key="", full_id="Q2", text="Never shown", max_marks=5)]
        db.add(q)
        db.commit()
    seen = student_view(w)
    locked(edit(w, item="Q2", model_answer="An answer"))
    locked(upload(w, "model_answer", MODEL_ANSWERS + b"Q2 An answer\n"))
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200
    assert student_view(w) == seen and [q["id"] for q in seen["questions"]] == ["Q1a", "Q1b"]


# ---------- still permitted ----------
def test_administrative_changes_stay_possible_and_keep_every_mark(published):
    w = published
    a = aid(w)
    before, seen = graded(), student_view(w)
    q1a = items(w)[0]
    # exactly what the page sends: every field, only the model answer changed
    crits = [{k: c[k] for k in ("code", "description", "max_marks", "partial_credit")} for c in q1a["rubric"]]
    assert edit(w, text=q1a["text"], max_marks=q1a["max_marks"], criteria=crits,
                model_answer="A clearer model answer.").status_code == 200
    assert items(w)[0]["model_answer"] == "A clearer model answer."
    for kind in ("notes", "reference", "lecture_notes"):
        assert upload(w, kind, f"More about TCP, as {kind}.".encode()).status_code == 201
    assert upload(w, "model_answer", MODEL_ANSWERS + b"(second version)\n").status_code == 201
    assert upload(w, "question_paper", QUESTION_PAPER).json()["duplicate"] is True  # the same paper: nothing changes
    assert w["alice"].post(f"/assessments/{a}/approve").status_code == 200
    r = access(w["alice"], a, instructions=INSTRUCTIONS, student_uploads_open=True,
               uploads_close_at="2099-01-01T10:00:00+00:00")
    assert r.status_code == 200 and r.json()["uploads"] == "open"
    assert w["alice"].post(f"/assessments/{a}/students", json={"students": [{"roll_no": "R050"}]}).status_code == 200
    assert w["alice"].post(f"/assessments/{a}/members", json={"email": "bob@example.test", "role": "grader"}
                           ).status_code == 200
    assert graded() == before
    assert student_view(w) == seen


def test_the_rubric_stays_editable_while_only_questions_are_shown(shown):
    """Students see no rubric until a result is published. (Rubrics used by graded answers are refused separately.)"""
    w = shown
    with new_session() as db:
        db.query(m.CriterionScore).delete()
        db.query(m.Evidence).delete()
        db.commit()
    assert edit(w, criteria=[{"description": "Some new criterion", "max_marks": 4}]).status_code == 200
    assert upload(w, "rubric", NEW_RUBRIC).status_code == 201


def test_a_draft_assessment_is_fully_editable(world):
    """Before the first approval nothing was shown, even with the setting already on; and another assessment's
    publication locks nothing here."""
    w = world
    publish_result(w)
    r = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "Draft"})
    draft = {**w, "X": {**w["X"], "id": r.json()["id"]}}
    show_questions(draft, instructions="First version")
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS), ("rubric", RUBRIC),
                          ("question_paper", NEW_PAPER), ("rubric", NEW_RUBRIC)):
        assert upload(draft, kind, content).status_code == 201, kind
    assert edit(draft, text="Edited?", max_marks=7, model_answer="Edited.",
                criteria=[{"description": "Edited criterion", "max_marks": 7}]).status_code == 200
    q1a = items(draft)[0]
    assert (q1a["text"], q1a["max_marks"], q1a["rubric"][0]["description"]) == ("Edited?", 7, "Edited criterion")
    assert access(w["alice"], aid(draft), instructions="Second version").status_code == 200


def test_an_approved_but_unpublished_assessment_is_editable(world):
    assert edit(world, text="Clarified wording?").status_code == 200
    fresh = without_sheets(world)  # a paper cannot change the maximum marks of a marked question (max-marks PR)
    assert upload(fresh, "question_paper", NEW_PAPER).status_code == 201


# ---------- withdrawing, correcting and publishing again ----------
def test_a_correction_needs_the_result_unpublished_first(with_result):
    w = with_result
    before = graded()["reviews"]
    unpublish_result(w)
    assert student_view(w)["results"] == []
    assert edit(w, text="Corrected question?").status_code == 200
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200  # required since the lost-answer PR
    refused = w["alice"].post(f"/submissions/{w['X']['submission']}/publish")
    assert refused.status_code == 409 and "Q1a (question)" in refused.json()["detail"]  # those marks were for the old question
    assert student_view(w)["results"] == [] and graded()["reviews"] == before
    decided = w["alice"].post(f"/responses/{w['X']['responses'][0]}/review",
                              json={"action": "MODIFY", "final_marks": 4, "comment": "Right for the corrected question too"})
    assert decided.status_code == 200
    assert w["alice"].post(f"/submissions/{w['X']['submission']}/publish").status_code == 200
    assert student_view(w)["results"][0]["questions"][0]["question_text"] == "Corrected question?"
    after = graded()["reviews"]
    assert len(after) == len(before) + 1 and all(r in after for r in before)
    locked(edit(w, text="Again?"))


def test_a_correction_needs_the_questions_hidden_first(world):
    """Before anyone has submitted an answer."""
    w = without_sheets(world)
    show_questions(w)
    locked(edit(w, text="While shown?"))
    r = access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.", instructions="A new exam.")  # one audited request
    assert r.status_code == 200
    assert student_view(w)["questions"] == []
    assert edit(w, text="Corrected question?", max_marks=5).status_code == 200
    assert upload(w, "question_paper", NEW_PAPER).status_code == 201
    show_questions(w)
    locked(edit(w, text="Again?"))


def test_the_page_is_told_why_content_is_locked(world):
    w = world

    def lock():
        return w["gina"].get(f"/assessments/{aid(w)}").json()["content_lock"]
    assert lock() == {"questions_shown": False, "results_published": False, "answered": False}
    show_questions(w)
    assert lock() == {"questions_shown": True, "results_published": False, "answered": True}  # X has a sheet
    publish_result(w)
    assert lock() == {"questions_shown": True, "results_published": True, "answered": True}
    unpublish_result(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert lock() == {"questions_shown": False, "results_published": False, "answered": True}


# ---------- races ----------
def test_a_content_change_waits_for_a_publication_in_progress(world, db_engine):
    """PostgreSQL: publishing has the assessment row but has not committed. The edit waits, then sees it published."""
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")
    w = world
    accept_all(w["alice"], w["X"])
    body = {"text": "Slipped in?"}
    sq = items(w)[0]["id"]
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        review_service.publish_result(db, uuid.UUID(w["X"]["submission"]), reviewer="Alice")
        db.flush()
        pending = pool.submit(w["alice"].request, "PATCH", f"/assessments/{aid(w)}/subquestions/{sq}", json=body)
        with pytest.raises(TimeoutError):
            pending.result(timeout=1)
        db.commit()
        locked(pending.result(timeout=20))
    with new_session() as db:
        assert content_lock.current(db, uuid.UUID(aid(w))).results_published


def test_an_edit_waits_for_an_answer_sheet_being_uploaded(world, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")
    w = without_sheets(world)
    show_questions(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200  # an edit is allowed right now
    sq = items(w)[0]["id"]
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        submission_service.upload_submission(db, db.get(m.Assessment, uuid.UUID(aid(w))), roll_no="R001",
                                             student_name="", filename="s.png", content=png(61), actor="Alice")
        pending = pool.submit(w["alice"].request, "PATCH", f"/assessments/{aid(w)}/subquestions/{sq}",
                              json={"text": "Slipped in?"})
        with pytest.raises(TimeoutError):
            pending.result(timeout=1)
        db.commit()
        locked(pending.result(timeout=20))


def test_an_answer_sheet_waits_for_an_edit_and_is_then_refused(world, db_engine):
    """The sheet answered the questions as they were; the edited ones are not approved yet."""
    if db_engine.dialect.name != "postgresql":
        pytest.skip("needs row locks")
    w = without_sheets(world)
    with ThreadPoolExecutor(1) as pool, new_session() as db:
        sq = db.get(m.SubQuestion, uuid.UUID(items(w)[0]["id"]))
        assert materials_service.edit_subquestion(db, sq, text="Edited first", max_marks=None, model_answer=None,
                                                  criteria=None, actor="Alice")
        db.flush()
        pending = pool.submit(faculty_upload, w)
        with pytest.raises(TimeoutError):
            pending.result(timeout=1)
        db.commit()
        r = pending.result(timeout=20)
    assert r.status_code == 422 and "must be approved" in r.json()["detail"]
    with new_session() as db:
        assert db.query(m.Submission).filter_by(assessment_id=uuid.UUID(aid(w))).count() == 0


# ---------- once students have answered, withdrawing does not unlock ----------
def _answered_by_student(w):
    show_questions(w, student_uploads_open=True)
    assert student_upload(w["sam"], aid(w)).status_code == 201


def _answered_on_paper(w):
    show_questions(w)
    assert faculty_upload(w).status_code == 201


def _submitted_while_hidden(w):
    """Shown, hidden again, and only then answered."""
    show_questions(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert faculty_upload(w).status_code == 201


@pytest.fixture(params=[_answered_by_student, _answered_on_paper, _submitted_while_hidden], ids=lambda f: f.__name__[1:])
def answered(world, request):
    """Shown, answered, and then hidden again."""
    w = without_sheets(world)
    request.param(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    return w


def _audit_rows():
    with new_session() as db:
        return [(str(a.id), a.action, a.payload) for a in db.query(m.AuditLog).order_by(m.AuditLog.created_at, m.AuditLog.id)]


def test_hiding_answered_questions_does_not_unlock_them(answered):
    w = answered
    before, history = stored(w), _audit_rows()
    for r in (
        edit(w, text="A different question?"),
        edit(w, text=""),
        edit(w, item="Q1b", max_marks=9),
        edit(w, text="Smuggled?", model_answer="with a permitted change"),
        upload(w, "question_paper", NEW_PAPER),
        upload(w, "pyq", NEW_PAPER),
        upload(w, "model_answer", b"Q9 An answer to a new question.\n"),
        upload(w, "rubric", b"Q9\n- A criterion for a new question (2 marks)\n"),
        access(w["alice"], aid(w), instructions="Answer any one question."),
        access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.", instructions="Answer any one question."),
        access(w["alice"], aid(w), questions_visible=True, instructions="Answer any one question."),
    ):
        locked(r)
        assert "Hiding the questions or unpublishing a result does not lift this" in r.json()["detail"]
        assert stored(w) == before
    assert _audit_rows() == history  # a refusal records no edit
    show_questions(w)
    assert [(q["id"], q["text"], q["max_marks"]) for q in student_view(w)["questions"]] == [
        ("Q1a", "Explain the TCP three-way handshake. [4 marks]", 4.0),
        ("Q1b", "State the purpose of the sliding window. [2 marks]", 2.0)]


def test_unpublishing_and_hiding_together_do_not_unlock_answered_questions(world):
    w = world
    show_questions(w)
    publish_result(w)
    marks = graded()
    unpublish_result(w)
    assert access(w["alice"], aid(w), questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    locked(edit(w, text="Different?"))
    locked(upload(w, "question_paper", NEW_PAPER))
    assert w["alice"].post(f"/submissions/{w['X']['submission']}/publish").status_code == 200
    assert graded() == marks


def test_a_hidden_question_list_gains_no_question_after_answers(answered):
    w = answered
    with new_session() as db:
        q = m.Question(assessment_id=uuid.UUID(aid(w)), qid="Q2")
        q.subquestions = [m.SubQuestion(key="", full_id="Q2", text="Never shown", max_marks=5)]
        db.add(q)
        db.commit()
    locked(edit(w, item="Q2", model_answer="An answer"))
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200
    show_questions(w)
    assert [q["id"] for q in student_view(w)["questions"]] == ["Q1a", "Q1b"]


def test_no_other_account_or_older_route_changes_answered_questions(answered):
    w = answered
    before = stored(w)
    for who, status in (("gina", 404), ("bob", 404), ("admin", 404), ("sam", 403)):  # no graders on this one
        assert edit(w, who, text="Mine now?").status_code == status, who
        assert upload(w, "question_paper", NEW_PAPER, who).status_code == status, who
    assert w["alice"].post("/materials/ingest", data={"kind": "question_paper", "assessment_id": aid(w)},
                           files={"file": ("new.txt", NEW_PAPER)}).status_code == 200
    assert w["alice"].post("/materials/approve", json={
        "assessment_id": aid(w), "document_type": "question_paper", "filename": "new.txt",
        "questions": [{"question_id": "Q1a", "question_text": "Explain UDP.", "model_answer": "UDP is…",
                       "source": "new.txt", "mapping_confidence": 1.0, "detected": True}]}).status_code == 200
    assert {**stored(w), "audit": 0} == {**before, "audit": 0}
    locked(edit(w, text="After all that?"))


def test_marking_material_stays_editable_after_answers(answered):
    """Students never see the model answer, nor the rubric before a result is published."""
    w = answered
    assert edit(w, model_answer="A better model answer.",
                criteria=[{"description": "Some new criterion", "max_marks": 4}]).status_code == 200
    assert upload(w, "notes", REFERENCE).status_code == 201
    assert w["alice"].post(f"/assessments/{aid(w)}/approve").status_code == 200


def test_questions_never_shown_stay_correctable_after_a_paper_exam(world):
    """Faculty uploaded the sheets: the question text here is their transcription, which no student has seen. Turning
    the setting on and off before the first approval showed nothing."""
    w = world
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "Paper"}).json()["id"]
    w = {**w, "X": {**w["X"], "id": a}}
    show_questions(w)
    assert access(w["alice"], a, questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS), ("rubric", RUBRIC)):
        assert upload(w, kind, content).status_code == 201
    assert w["alice"].post(f"/assessments/{a}/approve").status_code == 200
    assert faculty_upload(w).status_code == 201
    assert edit(w, text="Transcribed correctly now").status_code == 200


def test_questions_shown_by_their_first_approval_count_as_shown(world):
    """The setting was on before the approval, so the approval showed them."""
    w = world
    a = w["alice"].post("/assessments", json={"subject_code": "CN", "subject_name": "CN", "title": "Early"}).json()["id"]
    w = {**w, "X": {**w["X"], "id": a}}
    show_questions(w)
    for kind, content in (("question_paper", QUESTION_PAPER), ("model_answer", MODEL_ANSWERS)):
        assert upload(w, kind, content).status_code == 201
    assert w["alice"].post(f"/assessments/{a}/approve").status_code == 200
    assert access(w["alice"], a, questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert faculty_upload(w).status_code == 201
    locked(edit(w, text="Different?"))
