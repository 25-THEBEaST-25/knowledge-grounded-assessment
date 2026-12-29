"""Students: assigned assessments, instructions and questions, their own uploads; owners: the roster and settings.

Uses the world of test_assessment_access: Alice owns X (R001, Sam's roll number), Bob owns Y (R002, Sue's); Gina
grades X; Pat grades X and may publish. Made-up people only. Runs on SQLite, and PostgreSQL when configured."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.tests.account_helpers import PASSWORD, client, csrf, db_engine, fast_hashing  # noqa: F401
from backend.tests.assessment_helpers import MODEL_ANSWERS, png
from backend.tests.test_assessment_access import Account, world  # noqa: F401 (world is a fixture)


def access(who, aid, **body):
    return who.request("PATCH", f"/assessments/{aid}/student-access", json=body)


def open_x(w, **extra):
    r = access(w["alice"], w["X"]["id"], student_uploads_open=True, questions_visible=True,
               instructions="Answer all questions. Write clearly.", **extra)
    assert r.status_code == 200, r.text
    return r.json()


def new_student(w, roll: str, email: str) -> Account:
    """Alice puts `roll` on X's roster and invites it; the student registers and is signed in."""
    x = w["X"]["id"]
    assert w["alice"].post(f"/assessments/{x}/students", json={"students": [{"roll_no": roll, "name": "New"}]}
                           ).status_code == 200
    inv = w["alice"].post("/auth/invites", json={"role": "student", "roll_no": roll, "assessment_id": x})
    assert inv.status_code == 201, inv.text
    c = TestClient(app)
    r = c.post("/auth/register", json={"code": inv.json()["code"], "email": email, "name": "New Student",
                                       "password": PASSWORD})
    assert r.status_code == 200, r.text
    acct = Account.__new__(Account)
    acct.c, acct.token = c, csrf(c)
    return acct


def upload(who, aid, content=None, name="mine.png"):
    """As the page does: for the questions and instructions it shows now."""
    page = who.get(f"/students/me/assessments/{aid}").json()
    versions = {k: page.get(k) or "" for k in ("questions_version", "instructions_version")}
    return who.post(f"/students/me/assessments/{aid}/submissions", data=versions, files={"file": (name, png(42) if content is None else content)})


# ---------- existing assessments change nothing for students ----------
def test_an_existing_assessment_shows_its_student_nothing_new(world):
    w = world
    rows = w["sam"].get("/students/me/assessments").json()
    assert [r["title"] for r in rows] == ["Quiz X"]  # assigned through the sheet faculty uploaded
    x = rows[0]
    assert (x["uploads"], x["can_upload"], x["questions_available"], x["instructions"]) == ("closed", False, False, "")
    detail = w["sam"].get(f"/students/me/assessments/{w['X']['id']}").json()
    assert detail["questions"] == []
    assert [s["by_you"] for s in detail["submissions"]] == [False]
    assert upload(w["sam"], w["X"]["id"]).status_code == 422  # uploads closed


def test_students_see_only_assessments_they_are_assigned(world):
    w = world
    assert [r["title"] for r in w["sue"].get("/students/me/assessments").json()] == ["Quiz Y"]
    for path in (f"/students/me/assessments/{w['X']['id']}", "/students/me/assessments/not-a-uuid",
                 f"/students/me/assessments/{uuid.uuid4()}"):
        assert w["sue"].get(path).status_code == 404, path
    open_x(w)
    assert upload(w["sue"], w["X"]["id"]).status_code == 404  # not hers, open or not


def test_staff_cannot_use_the_student_routes(world):
    w = world
    for who in ("alice", "admin"):
        assert w[who].get("/students/me/assessments").status_code == 403
        assert upload(w[who], w["X"]["id"]).status_code == 403


# ---------- what students see ----------
def test_questions_appear_only_when_visible_and_never_with_answers_or_rubrics(world):
    w = world
    open_x(w)
    r = w["sam"].get(f"/students/me/assessments/{w['X']['id']}")
    body = r.json()
    assert body["instructions"] == "Answer all questions. Write clearly."
    assert [(q["id"], q["max_marks"]) for q in body["questions"]] == [("Q1a", 4.0), ("Q1b", 2.0)]
    assert set(body["questions"][0]) == {"id", "text", "max_marks"}
    for secret in ("SYN-ACK and the client answers", "Server replies SYN-ACK (2 marks)", "Reference notes",
                   "ai_marks", "ai_total", "evidence", "confidence", "storage_path"):
        assert secret not in r.text, secret
    assert MODEL_ANSWERS.decode()[:40] not in r.text
    assert access(w["alice"], w["X"]["id"], questions_visible=False, hide_reason="A question was wrong.").status_code == 200
    assert w["sam"].get(f"/students/me/assessments/{w['X']['id']}").json()["questions"] == []


def test_a_student_sees_no_mark_before_publishing(world):
    w = world
    view = w["sam"].get(f"/students/me/assessments/{w['X']['id']}")
    assert view.json()["submissions"][0]["status"] == "Being marked by your faculty"
    assert "final" not in view.text and "marks\":" not in view.text.replace("max_marks", "")


# ---------- uploading ----------
def test_a_rostered_student_uploads_once_and_faculty_take_it_from_there(world):
    w = world
    open_x(w)
    nia = new_student(w, "R010", "nia@example.test")
    rows = nia.get("/students/me/assessments").json()
    assert [(r["title"], r["can_upload"]) for r in rows] == [("Quiz X", True)]

    r = upload(nia, w["X"]["id"])
    assert r.status_code == 201, r.text
    sid = r.json()["submission_id"]
    view = nia.get(f"/students/me/assessments/{w['X']['id']}").json()
    assert view["can_upload"] is False
    assert [(s["by_you"], s["status"]) for s in view["submissions"]] == [(True, "Being marked by your faculty")]

    again = upload(nia, w["X"]["id"], png(43))
    assert again.status_code == 409 and "already submitted" in again.json()["detail"]
    assert nia.get(f"/submissions/{sid}").status_code == 403  # the faculty view is not for students

    sub = w["alice"].get(f"/submissions/{sid}").json()  # OCR ran in the background; faculty confirm it as usual
    assert sub["student"]["roll_no"] == "R010" and sub["status"] == "NEEDS_REVIEW" and not sub["ocr_review_confirmed"]
    with new_session() as db:
        row = db.get(m.Submission, uuid.UUID(sid))
        nia_id = db.query(m.User).filter_by(email="nia@example.test").one().id
        assert row.submitted_by_user_id == nia_id
        actions = [a.action for a in db.query(m.AuditLog).filter_by(entity_id=sid)]
    assert "submission.uploaded" in actions


def test_uploads_respect_the_deadline_and_approval(world):
    w = world
    nia = new_student(w, "R010", "nia@example.test")
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    state = open_x(w, uploads_close_at=past)
    assert state["uploads"] == "deadline_passed"
    r = upload(nia, w["X"]["id"])
    assert r.status_code == 422 and "deadline" in r.json()["detail"]
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert access(w["alice"], w["X"]["id"], uploads_close_at=future).json()["uploads"] == "open"
    naive = access(w["alice"], w["X"]["id"], uploads_close_at="2030-01-01T10:00:00")
    assert naive.status_code == 422  # a deadline without a time zone is ambiguous

    with new_session() as db:  # a new upload of material returns an assessment to DRAFT
        db.get(m.Assessment, uuid.UUID(w["X"]["id"])).status = "DRAFT"
        db.commit()
    r = upload(nia, w["X"]["id"])
    assert r.status_code == 422 and "not ready" in r.json()["detail"]


def test_an_invalid_file_is_refused_and_nothing_is_stored(world):
    w = world
    open_x(w)
    nia = new_student(w, "R010", "nia@example.test")
    for name, content in (("sheet.png", b"not an image"), ("sheet.exe", png(1)), ("sheet.png", b"")):
        r = upload(nia, w["X"]["id"], content, name)
        assert r.status_code == 422, (name, r.text)
    with new_session() as db:
        st = db.query(m.Student).filter_by(roll_key="r010").one()
        assert db.query(m.Submission).filter_by(student_id=st.id).count() == 0
    assert upload(nia, w["X"]["id"]).status_code == 201  # a refused file does not use up the one upload


def test_a_student_write_needs_its_csrf_token(world):
    w = world
    open_x(w)
    r = w["sam"].c.post(f"/students/me/assessments/{w['X']['id']}/submissions", files={"file": ("a.png", png(5))})
    assert r.status_code == 403


# ---------- owners: settings and roster ----------
def test_only_owners_change_student_settings_and_the_roster(world):
    w = world
    x = w["X"]["id"]
    roster = {"students": [{"roll_no": "R020"}]}
    for who, status in (("gina", 403), ("pat", 403), ("bob", 404), ("admin", 403), ("sam", 403)):
        assert access(w[who], x, student_uploads_open=True).status_code == status, who
        assert w[who].post(f"/assessments/{x}/students", json=roster).status_code == status, who
    assert w["gina"].get(f"/assessments/{x}/students").status_code == 200  # graders may look
    assert w["bob"].get(f"/assessments/{x}/students").status_code == 404
    with new_session() as db:
        a = db.get(m.Assessment, uuid.UUID(x))
        assert (a.student_uploads_open, a.questions_visible) == (False, False)
        assert db.query(m.AssessmentStudent).count() == 0


def test_roster_changes_are_audited_and_removal_keeps_submissions(world):
    w = world
    x = w["X"]["id"]
    r = w["alice"].post(f"/assessments/{x}/students", json={"students": [{"roll_no": "R030", "name": "Ola"},
                                                                         {"roll_no": "r001"}]})
    assert r.json() == {"added": ["R030", "R001"], "already_on_roster": []}
    again = w["alice"].post(f"/assessments/{x}/students", json={"students": [{"roll_no": "R030"}]})
    assert again.json() == {"added": [], "already_on_roster": ["R030"]}
    rows = {r["roll_no"]: r for r in w["alice"].get(f"/assessments/{x}/students").json()}
    assert rows["R001"] == {"roll_no": "R001", "name": "Student", "on_roster": True, "has_account": True,
                            "submitted": True}
    assert rows["R030"]["submitted"] is False and rows["R030"]["has_account"] is False

    assert w["alice"].request("DELETE", f"/assessments/{x}/students/R001", json={"reason": "Wrong course."}).status_code == 200
    assert w["alice"].request("DELETE", f"/assessments/{x}/students/R001", json={"reason": "Wrong course."}).status_code == 404
    assert [r["title"] for r in w["sam"].get("/students/me/assessments").json()] == ["Quiz X"]  # the sheet remains
    open_x(w)
    with new_session() as db:
        actions = [a.action for a in db.query(m.AuditLog).filter_by(entity_id=x)]
        changed = db.query(m.AuditLog).filter_by(entity_id=x, action="assessment.student_access_changed").one()
    assert {"roster.added", "roster.removed", "assessment.student_access_changed"} <= set(actions)
    assert changed.actor_user_id == w["ids"]["alice"]
    assert changed.payload["student_uploads_open"] == {"from": False, "to": True}


def test_bad_roster_entries_change_nothing(world):
    w = world
    x = w["X"]["id"]
    for body in ({"students": []}, {"students": [{"roll_no": "R1\x00"}]}, {"students": [{"roll_no": "x" * 51}]},
                 {"students": [{"roll_no": "R040"}, {"roll_no": "   "}]}):
        assert w["alice"].post(f"/assessments/{x}/students", json=body).status_code == 422, body
    with new_session() as db:
        assert db.query(m.AssessmentStudent).count() == 0
        assert db.query(m.Student).filter_by(roll_key="r040").count() == 0


# ---------- invitations: no claiming another course's student ----------
def test_an_owner_cannot_invite_a_roll_number_from_a_course_they_do_not_own(world):
    w = world
    x = w["X"]["id"]
    with new_session() as db:  # R002's account link removed, so only the course rule can refuse the invitation
        db.query(m.Student).filter_by(roll_key="r002").one().user_id = None
        db.commit()
    assert w["alice"].post(f"/assessments/{x}/students", json={"students": [{"roll_no": "R002"}]}).status_code == 200
    r = w["alice"].post("/auth/invites", json={"role": "student", "roll_no": "R002", "assessment_id": x})
    assert r.status_code == 403 and "administrator" in r.json()["detail"]
    assert w["admin"].post("/auth/invites", json={"role": "student", "roll_no": "R002"}).status_code == 201
    # A roll number only on Alice's roster is hers to invite.
    assert w["alice"].post(f"/assessments/{x}/students", json={"students": [{"roll_no": "R050"}]}).status_code == 200
    assert w["alice"].post("/auth/invites", json={"role": "student", "roll_no": "R050",
                                                  "assessment_id": x}).status_code == 201
    # Not on any roster and no sheet: refused, as before.
    assert w["alice"].post("/auth/invites", json={"role": "student", "roll_no": "R060",
                                                  "assessment_id": x}).status_code == 403
