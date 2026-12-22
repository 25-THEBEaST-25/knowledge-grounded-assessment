"""Invitations, registration, password resets, deactivation and administration (accounts PR 2).
Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. Made-up people and codes only."""
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.api import login_throttle
from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import invitations, sessions
from backend.tests.account_helpers import (  # noqa: F401  (fixtures)
    OTHER_PASSWORD, PASSWORD, client, csrf, db_engine, fast_hashing, login, make_user,
)

NEW_PASSWORD = "copper meadow ribbon galaxy 83"


def signed_in(role: str, email: str | None = None):
    email = email or f"{role}@example.test"
    uid = make_user(email=email, name=f"Test {role.title()}", role=role)
    c = TestClient(app)
    assert login(c, email=email).status_code == 200
    return c, csrf(c), uid


def invite(c, token, **body):
    return c.post("/auth/invites", json=body, headers=token)


def register(code, email="new.person@example.test", name="New Person", password=NEW_PASSWORD, **extra):
    c = TestClient(app)
    return c, c.post("/auth/register", json={"code": code, "email": email, "name": name, "password": password, **extra})


def student_row(roll_no: str, name="Recorded Name"):
    with new_session() as db:
        s = m.Student(roll_no=roll_no, name=name)
        db.add(s)
        db.commit()
        return s.id


def assessment_with_submission(roll_no: str, owner_id=None):
    """An assessment with one submission for roll_no, owned by owner_id if given."""
    with new_session() as db:
        subject = m.Subject(code=f"S{uuid.uuid4().hex[:6]}", name="Networks")
        db.add(subject)
        db.flush()
        a = m.Assessment(subject_id=subject.id, title="Midterm")
        db.add(a)
        db.flush()
        student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no)).first()
        if student is None:
            student = m.Student(roll_no=roll_no, name="Recorded Name")
            db.add(student)
            db.flush()
        db.add(m.Submission(assessment_id=a.id, student_id=student.id, filename="s.png", file_sha256="0" * 64,
                            storage_path="x/s.png"))
        if owner_id:
            db.add(m.AssessmentMember(assessment_id=a.id, user_id=owner_id, role="owner"))
        db.commit()
        return str(a.id)


def audit_actions():
    with new_session() as db:
        return [a.action for a in db.query(m.AuditLog).order_by(m.AuditLog.created_at)]


# ---------- creating invitations ----------
def test_an_admin_invites_faculty_and_the_code_is_shown_once_and_stored_only_as_a_hash(client):
    admin, token, _ = signed_in("admin")
    r = invite(admin, token, role="faculty", email="Prof@Example.test")
    assert r.status_code == 201
    body = r.json()
    code = body["code"]
    assert len(code) >= 43 and body["state"] == "open" and body["email"] == "prof@example.test"
    with new_session() as db:
        (row,) = db.query(m.Invite).all()
        assert row.code_hash == invitations.code_hash(code)
        assert code not in repr([getattr(row, c.name) for c in m.Invite.__table__.columns])
        assert all(code not in repr(a.payload) for a in db.query(m.AuditLog))
    listed = admin.get("/auth/invites").json()
    assert [i["id"] for i in listed] == [body["id"]] and "code" not in listed[0]


def test_only_admins_invite_faculty_and_students_invite_nobody(client):
    faculty, f_token, _ = signed_in("faculty")
    student, s_token, _ = signed_in("student")
    assert invite(faculty, f_token, role="faculty").status_code == 403
    assert invite(student, s_token, role="student", roll_no="R1").status_code == 403
    assert student.get("/auth/invites").status_code == 403


def test_faculty_invite_students_only_for_roll_numbers_in_an_assessment_they_own(client):
    faculty, token, fid = signed_in("faculty")
    other_course = assessment_with_submission("R100")  # no owner
    owned = assessment_with_submission("R200", owner_id=fid)
    student_row("R300")  # exists, but has no submission in the owned assessment
    answers = {
        "no assessment": invite(faculty, token, role="student", roll_no="R200"),
        "not the owner": invite(faculty, token, role="student", roll_no="R100", assessment_id=other_course),
        "roll not in it": invite(faculty, token, role="student", roll_no="R300", assessment_id=owned),
        "unknown roll": invite(faculty, token, role="student", roll_no="R999", assessment_id=owned),
        "unknown assessment": invite(faculty, token, role="student", roll_no="R200", assessment_id=str(uuid.uuid4())),
    }
    assert {k: r.status_code for k, r in answers.items()} == {
        "no assessment": 403, "not the owner": 403, "roll not in it": 403, "unknown roll": 403,
        "unknown assessment": 422}
    ok = invite(faculty, token, role="student", roll_no="r200", assessment_id=owned)  # any case
    assert ok.status_code == 201 and ok.json()["roll_no"] == "R200"  # the form on record


def test_a_grader_cannot_invite_students(client):
    faculty, token, fid = signed_in("faculty")
    with new_session() as db:
        aid = assessment_with_submission("R200")
        db.add(m.AssessmentMember(assessment_id=uuid.UUID(aid), user_id=fid, role="grader", can_publish=True))
        db.commit()
    assert invite(faculty, token, role="student", roll_no="R200", assessment_id=aid).status_code == 403


def test_one_open_invitation_per_roll_number_and_none_for_a_linked_one(client):
    admin, token, _ = signed_in("admin")
    first = invite(admin, token, role="student", roll_no="R001")
    assert first.status_code == 201
    assert invite(admin, token, role="student", roll_no=" r001 ").status_code == 409
    assert admin.post(f"/auth/invites/{first.json()['id']}/revoke", headers=token).status_code == 200
    second = invite(admin, token, role="student", roll_no="R001")
    assert second.status_code == 201
    assert register(second.json()["code"])[1].status_code == 200
    assert invite(admin, token, role="student", roll_no="R001").status_code == 409  # linked now


def test_invitation_input_is_validated(client):
    admin, token, _ = signed_in("admin")
    assert invite(admin, token, role="admin").status_code == 422
    assert invite(admin, token, role="student").status_code == 422  # no roll number
    assert invite(admin, token, role="student", roll_no="R\x001").status_code == 422
    assert invite(admin, token, role="faculty", roll_no="R1").status_code == 422
    assert invite(admin, token, role="faculty", email="not an email").status_code == 422
    assert invite(admin, token, role="faculty", expires_in_hours=0).status_code == 422
    assert invite(admin, token, role="faculty", expires_in_hours=721).status_code == 422
    make_user(email="taken@example.test")
    assert invite(admin, token, role="faculty", email="taken@example.test").status_code == 409


def test_creating_and_revoking_need_the_csrf_token(client):
    admin, token, _ = signed_in("admin")
    assert admin.post("/auth/invites", json={"role": "faculty"}).status_code == 403
    inv = invite(admin, token, role="faculty").json()
    assert admin.post(f"/auth/invites/{inv['id']}/revoke").status_code == 403


# ---------- registering ----------
def test_a_student_registers_and_is_linked_to_the_existing_record_whatever_the_case(client):
    admin, token, _ = signed_in("admin")
    sid = student_row("R001", name="Name On Record")
    code = invite(admin, token, role="student", roll_no="r001").json()["code"]
    c, r = register(code, name="Chosen Name")
    assert r.status_code == 200
    me = c.get("/auth/me").json()["user"]  # logged in straight away
    assert me["role"] == "student" and me["roll_no"] == "R001" and me["name"] == "Chosen Name"
    with new_session() as db:
        st = db.get(m.Student, sid)
        assert st.user_id == uuid.UUID(me["id"]) and st.name == "Name On Record"  # the record keeps its name
        assert db.query(m.Student).count() == 1
    assert {"invite.created", "student.linked", "user.registered"} <= set(audit_actions())


def test_a_student_without_a_record_gets_one(client):
    admin, token, _ = signed_in("admin")
    code = invite(admin, token, role="student", roll_no="R777").json()["code"]
    _, r = register(code, name="Fresh Student")
    assert r.status_code == 200 and r.json()["user"]["roll_no"] == "R777"
    with new_session() as db:
        st = db.query(m.Student).filter_by(roll_key="r777").one()
        assert st.name == "Fresh Student" and st.user_id is not None


def test_role_and_roll_number_in_the_request_are_ignored(client):
    admin, token, _ = signed_in("admin")
    student_row("R002")
    code = invite(admin, token, role="student", roll_no="R001").json()["code"]
    _, r = register(code, role="admin", roll_no="R002", is_admin=True, user_id=str(uuid.uuid4()))
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "student" and r.json()["user"]["roll_no"] == "R001"
    with new_session() as db:
        assert db.query(m.Student).filter_by(roll_key="r002").one().user_id is None


def test_a_faculty_invitation_creates_a_faculty_account(client):
    admin, token, _ = signed_in("admin")
    code = invite(admin, token, role="faculty", email="prof@example.test").json()["code"]
    assert register(code, email="other@example.test")[1].status_code == 400  # bound to another address
    c, r = register(code, email="PROF@example.test")
    assert r.status_code == 200 and r.json()["user"]["role"] == "faculty"
    assert c.get("/auth/invites").status_code == 200


def test_a_code_works_once(client):
    admin, token, _ = signed_in("admin")
    code = invite(admin, token, role="faculty").json()["code"]
    assert register(code, email="a1@example.test")[1].status_code == 200
    r = register(code, email="a2@example.test")[1]
    assert r.status_code == 400 and r.json()["detail"] == invitations.INVALID_CODE


def test_simultaneous_registrations_with_one_code_create_one_account(client):
    admin, token, _ = signed_in("admin")
    student_row("R001")
    code = invite(admin, token, role="student", roll_no="R001").json()["code"]
    with ThreadPoolExecutor(6) as ex:
        answers = list(ex.map(lambda i: register(code, email=f"racer{i}@example.test")[1].status_code, range(6)))
    assert sorted(answers) == [200] + [400] * 5
    with new_session() as db:
        assert db.query(m.User).filter_by(role="student").count() == 1
        assert db.query(m.Student).filter(m.Student.user_id.isnot(None)).count() == 1


def test_expired_revoked_and_unknown_codes_get_one_answer(client):
    admin, token, _ = signed_in("admin")
    expired = invite(admin, token, role="faculty").json()
    revoked = invite(admin, token, role="faculty").json()
    with new_session() as db:
        db.get(m.Invite, uuid.UUID(expired["id"])).expires_at = sessions.now() - timedelta(seconds=1)
        db.commit()
    admin.post(f"/auth/invites/{revoked['id']}/revoke", headers=token)
    answers = [register(c)[1] for c in (expired["code"], revoked["code"], "made-up-code", "x" * 200)]
    assert {(r.status_code, r.json()["detail"]) for r in answers} == {(400, invitations.INVALID_CODE)}
    assert admin.get("/auth/invites").json()[0]["state"] in ("revoked", "expired")


def test_a_refused_registration_does_not_use_up_the_code(client):
    admin, token, _ = signed_in("admin")
    make_user(email="taken@example.test")
    code = invite(admin, token, role="faculty").json()["code"]
    assert register(code, password="short")[1].status_code == 422
    assert register(code, email="taken@example.test")[1].status_code == 409
    assert register(code, name="Bad\x00Name")[1].status_code == 422
    assert register(code)[1].status_code == 200


def test_a_roll_number_never_gets_a_second_account(client):
    admin, token, _ = signed_in("admin")
    first = invite(admin, token, role="student", roll_no="R001").json()["code"]
    with new_session() as db:  # a second open invitation that slipped past the creation check
        admin_id = db.query(m.User).filter_by(role="admin").one().id
        second_code = "second-code-for-the-same-roll-number-0000"
        db.add(m.Invite(code_hash=invitations.code_hash(second_code), role="student", roll_no="r001",
                        created_by=admin_id, expires_at=sessions.now() + timedelta(hours=1)))
        db.commit()
    assert register(first, email="owner@example.test")[1].status_code == 200
    r = register(second_code, email="intruder@example.test")[1]
    assert r.status_code == 409
    with new_session() as db:
        assert db.query(m.User).filter_by(email="intruder@example.test").first() is None
        assert db.query(m.Invite).filter_by(code_hash=invitations.code_hash(second_code)).one().used_at is None


def test_guessing_codes_is_limited_per_address_without_blocking_everyone(client):
    admin, token, _ = signed_in("admin")
    code = invite(admin, token, role="faculty").json()["code"]
    for i in range(login_throttle.ADDRESS_FAILURES):
        assert register(f"guess-{i}")[1].status_code == 400
    assert register("one-more")[1].status_code == 429
    # Someone at another address still registers: the wrong codes above were not one shared counter.
    real_client = TestClient(app, client=("198.51.100.7", 50000))
    r = real_client.post("/auth/register", json={"code": code, "email": "real@example.test", "name": "Real Person",
                                                 "password": NEW_PASSWORD})
    assert r.status_code == 200


def test_registration_needs_the_right_origin(client):
    admin, token, _ = signed_in("admin")
    code = invite(admin, token, role="faculty").json()["code"]
    r = TestClient(app).post("/auth/register", json={"code": code, "email": "x@example.test", "name": "X",
                                                     "password": NEW_PASSWORD}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert register(code)[1].status_code == 200  # not used up


def test_codes_and_passwords_never_reach_the_log(client, caplog):
    admin, token, _ = signed_in("admin")
    with caplog.at_level(logging.DEBUG):
        code = invite(admin, token, role="faculty").json()["code"]
        register(code, password="short")
        register(code)
    assert code not in caplog.text and NEW_PASSWORD not in caplog.text


# ---------- administration ----------
def test_admins_list_users_without_secrets_and_the_listing_is_audited(client):
    admin, token, _ = signed_in("admin")
    signed_in("faculty")
    r = admin.get("/auth/admin/users")
    assert r.status_code == 200 and {u["role"] for u in r.json()} == {"admin", "faculty"}
    assert "password" not in r.text and "argon2" not in r.text
    assert "admin.users_listed" in audit_actions()


def test_deactivation_ends_access_at_once_and_reactivation_does_not_revive_old_sessions(client):
    admin, token, _ = signed_in("admin")
    target, _, tid = signed_in("faculty")
    old_cookie = dict(target.cookies)
    r = admin.post(f"/auth/admin/users/{tid}/deactivate", headers=token)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert target.get("/auth/me").status_code == 401
    assert login(TestClient(app), email="faculty@example.test").status_code == 401
    assert admin.post(f"/auth/admin/users/{tid}/activate", headers=token).status_code == 200
    assert TestClient(app, cookies=old_cookie).get("/auth/me").status_code == 401
    assert login(TestClient(app), email="faculty@example.test").status_code == 200
    actions = audit_actions()
    assert "user.deactivated" in actions and "user.activated" in actions


def test_an_admin_cannot_lock_out_themselves_or_the_last_admin(client):
    admin, token, aid = signed_in("admin")
    assert admin.post(f"/auth/admin/users/{aid}/deactivate", headers=token).status_code == 409
    second = make_user(email="second.admin@example.test", role="admin")
    assert admin.post(f"/auth/admin/users/{second}/deactivate", headers=token).status_code == 200
    assert admin.post(f"/auth/admin/users/{uuid.uuid4()}/deactivate", headers=token).status_code == 404
    assert admin.post("/auth/admin/users/not-a-uuid/deactivate", headers=token).status_code == 404


def test_a_reset_code_sets_a_new_password_once_and_ends_every_session(client):
    admin, token, _ = signed_in("admin")
    target, _, tid = signed_in("faculty")
    first = admin.post(f"/auth/admin/users/{tid}/reset-code", headers=token).json()["code"]
    code = admin.post(f"/auth/admin/users/{tid}/reset-code", headers=token).json()["code"]  # replaces the first
    reset = TestClient(app)
    assert reset.post("/auth/reset-password", json={"code": first, "new_password": NEW_PASSWORD}).status_code == 400
    assert reset.post("/auth/reset-password", json={"code": code, "new_password": "short"}).status_code == 422
    assert reset.post("/auth/reset-password", json={"code": code, "new_password": NEW_PASSWORD}).status_code == 200
    assert reset.post("/auth/reset-password", json={"code": code, "new_password": OTHER_PASSWORD}).status_code == 400
    assert target.get("/auth/me").status_code == 401
    assert login(TestClient(app), email="faculty@example.test").status_code == 401
    assert login(TestClient(app), email="faculty@example.test", password=NEW_PASSWORD).status_code == 200
    with new_session() as db:
        assert all(code not in repr(a.payload) for a in db.query(m.AuditLog))


def test_no_reset_code_for_a_deactivated_account_and_codes_stop_working_on_deactivation(client):
    admin, token, _ = signed_in("admin")
    _, _, tid = signed_in("faculty")
    code = admin.post(f"/auth/admin/users/{tid}/reset-code", headers=token).json()["code"]
    admin.post(f"/auth/admin/users/{tid}/deactivate", headers=token)
    assert admin.post(f"/auth/admin/users/{tid}/reset-code", headers=token).status_code == 409
    r = TestClient(app).post("/auth/reset-password", json={"code": code, "new_password": NEW_PASSWORD})
    assert r.status_code == 400


def test_admin_changes_need_the_csrf_token(client):
    admin, _, _ = signed_in("admin")
    _, _, tid = signed_in("faculty")
    assert admin.post(f"/auth/admin/users/{tid}/deactivate").status_code == 403
    assert admin.post(f"/auth/admin/users/{tid}/reset-code").status_code == 403


def test_faculty_cannot_use_invitations_to_find_out_which_emails_have_accounts(client):
    faculty, token, _ = signed_in("faculty")
    make_user(email="someone@example.test")
    for email in ("someone@example.test", "nobody@example.test"):
        r = invite(faculty, token, role="student", roll_no="R1", email=email)
        assert r.status_code == 403  # the same answer either way


def test_deactivating_staff_revokes_the_codes_they_issued(client):
    admin, token, _ = signed_in("admin")
    second, s_token, sid = signed_in("admin", email="second.admin@example.test")
    target = make_user(email="target@example.test")
    invite_code = invite(second, s_token, role="faculty").json()["code"]
    reset_code = second.post(f"/auth/admin/users/{target}/reset-code", headers=s_token).json()["code"]
    assert admin.post(f"/auth/admin/users/{sid}/deactivate", headers=token).status_code == 200
    assert register(invite_code)[1].status_code == 400
    r = TestClient(app).post("/auth/reset-password", json={"code": reset_code, "new_password": NEW_PASSWORD})
    assert r.status_code == 400


def test_sessions_that_ended_over_a_week_ago_are_deleted_at_a_login(client):
    uid = make_user()
    with new_session() as db:
        for days in (8, 6):
            ended = sessions.now() - timedelta(days=days)
            db.add(m.UserSession(user_id=uid, token_hash=uuid.uuid4().hex * 2, last_seen_at=ended, expires_at=ended))
        db.commit()
    assert login(TestClient(app)).status_code == 200
    with new_session() as db:
        assert db.query(m.UserSession).count() == 2  # the 6-day-old one and the new login
