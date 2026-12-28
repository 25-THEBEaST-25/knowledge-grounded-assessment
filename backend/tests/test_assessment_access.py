"""Per-assessment authorization (accounts PR 3): who may see and change which assessment, answer sheet and result.

The world: Alice owns assessment X (student R001), Bob owns assessment Y (student R002). Gina grades X without the
right to publish; Pat grades X and may publish. Sam is the student account for R001, Sue for R002. An admin manages
accounts and members. Everything is created through the API with sessions, as a real user would. Made-up people only.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from qdrant_client import QdrantClient

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.main import app
from backend.app.services import materials_service, ocr_service, orchestrator_service, rag_service, text_evaluator
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401
from backend.tests.assessment_helpers import (
    GOOD_SHEET, MODEL_ANSWERS, QUESTION_PAPER, REFERENCE, RUBRIC, FakeOCR, HashEmbedder, fake_llm_factory, png,
)
from backend.tests.auth_helpers import OLD_KEY


class Account:
    """A logged-in browser: cookie plus CSRF token on every request."""

    def __init__(self, email: str):
        self.c = TestClient(app)
        assert login(self.c, email=email).status_code == 200
        self.token = csrf(self.c)

    def request(self, method, url, headers=None, **kw):
        return self.c.request(method, url, headers={**self.token, **(headers or {})}, **kw)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)


def build_assessment(who: Account, title: str, roll: str, seed: int) -> dict:
    """Create, fill, approve and grade one assessment with one answer sheet, as its owner."""
    r = who.post("/assessments", json={"subject_code": "CN", "subject_name": "Computer Networks", "title": title})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    for kind, data, name in [("question_paper", QUESTION_PAPER, "q.txt"), ("model_answer", MODEL_ANSWERS, "a.txt"),
                             ("reference", REFERENCE, "ref.txt"), ("rubric", RUBRIC, "r.txt")]:
        assert who.post(f"/assessments/{aid}/documents", data={"kind": kind}, files={"file": (name, data)}).status_code == 201
    assert who.post(f"/assessments/{aid}/approve").status_code == 200
    r = who.post(f"/assessments/{aid}/submissions", data={"roll_no": roll, "student_name": "Student"},
                 files={"file": ("sheet.png", png(seed))})
    assert r.status_code == 201, r.text
    sid = r.json()["submission_id"]
    assert who.post(f"/submissions/{sid}/process", params={"sync": "true"}).status_code == 202
    assert who.post(f"/submissions/{sid}/confirm-ocr").status_code == 200
    assert who.post(f"/submissions/{sid}/evaluate", params={"sync": "true"}).status_code in (200, 202)
    sub = who.get(f"/submissions/{sid}").json()
    with new_session() as db:
        doc = db.query(m.Document).filter_by(assessment_id=uuid.UUID(aid)).first()
        sq = db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == uuid.UUID(aid)).first()
    return {"id": aid, "submission": sid, "responses": [r["id"] for r in sub["responses"]], "document": str(doc.id),
            "subquestion": str(sq.id)}


def accept_all(who: Account, x: dict) -> None:
    for rid in x["responses"]:
        assert who.post(f"/responses/{rid}/review", json={"action": "ACCEPT"}).status_code == 200


@pytest.fixture()
def world(client, monkeypatch):
    """On SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set (the db_engine fixture). External services
    are the same fakes as in test_assessment_workflow."""
    rag_service.set_rag(rag_service.RAG(client=QdrantClient(":memory:"), embedder=HashEmbedder(), collection="t"))
    ocr_service.set_ocr_backend(FakeOCR(GOOD_SHEET))
    ocr_service.clear_ocr_cache()
    monkeypatch.setattr(text_evaluator, "_default_llm", fake_llm_factory())
    yield _build_world()
    rag_service.set_rag(None)


def _build_world():
    ids = {}
    for name, role in [("admin", "admin"), ("alice", "faculty"), ("bob", "faculty"), ("gina", "faculty"),
                       ("pat", "faculty"), ("sam", "student"), ("sue", "student")]:
        ids[name] = make_user(email=f"{name}@example.test", name=name.title(), role=role)
    w = {name: Account(f"{name}@example.test") for name in ids}
    w["ids"] = ids
    w["X"] = build_assessment(w["alice"], "Quiz X", "R001", seed=1)
    w["Y"] = build_assessment(w["bob"], "Quiz Y", "R002", seed=2)
    with new_session() as db:  # link the students as registration would
        for name, roll in (("sam", "r001"), ("sue", "r002")):
            db.query(m.Student).filter_by(roll_key=roll).one().user_id = ids[name]
        db.commit()
    add = w["alice"].post(f"/assessments/{w['X']['id']}/members", json={"email": "gina@example.test", "role": "grader"})
    assert add.status_code == 200, add.text
    add = w["alice"].post(f"/assessments/{w['X']['id']}/members",
                          json={"email": "pat@example.test", "role": "grader", "can_publish": True})
    assert add.status_code == 200, add.text
    return w


def routes(x: dict) -> list:
    """Every per-assessment route, with what it needs: view, grade, publish or manage."""
    a, s, r = x["id"], x["submission"], x["responses"][0]
    doc_files = {"data": {"kind": "notes"}, "files": {"file": ("n.txt", REFERENCE)}}
    sheet = {"data": {"roll_no": "R009", "student_name": "New"}, "files": {"file": ("s.png", png(9))}}
    return [
        ("view", "GET", f"/assessments/{a}", {}),
        ("view", "GET", f"/assessments/{a}/dashboard", {}),
        ("view", "GET", f"/assessments/{a}/audit", {}),
        ("view", "GET", f"/assessments/{a}/members", {}),
        ("view", "GET", f"/submissions/{s}", {}),
        ("view", "GET", f"/submissions/{s}/page/1", {}),
        ("view", "GET", f"/submissions/{s}/file", {}),
        ("grade", "POST", f"/submissions/{s}/process", {"params": {"sync": "true", "force": "true"}}),
        ("grade", "POST", f"/submissions/{s}/confirm-ocr", {}),
        ("grade", "POST", f"/submissions/{s}/evaluate", {"params": {"sync": "true"}}),
        ("grade", "PATCH", f"/responses/{r}/text", {"json": {"text": "changed"}}),
        ("grade", "POST", f"/responses/{r}/review", {"json": {"action": "ACCEPT"}}),
        ("publish", "POST", f"/submissions/{s}/publish", {}),
        ("manage", "POST", f"/assessments/{a}/documents", doc_files),
        ("manage", "PATCH", f"/assessments/{a}/subquestions/{x['subquestion']}", {"json": {"text": "Edited?"}}),
        ("manage", "POST", f"/assessments/{a}/approve", {}),
        ("manage", "POST", f"/assessments/{a}/submissions", sheet),
        ("manage", "POST", f"/assessments/{a}/members", {"json": {"email": "bob@example.test", "role": "grader"}}),
    ]


ROUTE_IDS = [f"{need}:{method} {url.split('/')[1]}/…/{url.split('/')[-1]}" for need, method, url, _ in routes(
    {"id": "A", "submission": "S", "responses": ["R"], "subquestion": "Q"})]


def snapshot_of_x(x: dict) -> dict:
    with new_session() as db:
        return {"documents": db.query(m.Document).filter_by(assessment_id=uuid.UUID(x["id"])).count(),
                "submissions": db.query(m.Submission).filter_by(assessment_id=uuid.UUID(x["id"])).count(),
                "reviews": db.query(m.HumanReview).count(),
                "members": db.query(m.AssessmentMember).filter_by(assessment_id=uuid.UUID(x["id"])).count(),
                "published": db.query(m.AssessmentResult).filter_by(published=True).count(),
                "texts": sorted(r.text for r in db.query(m.StudentResponse))}


# ---------- cross-faculty and cross-assessment ----------
@pytest.mark.parametrize("index", range(len(ROUTE_IDS)), ids=ROUTE_IDS)
def test_another_faculty_account_gets_404_on_every_route_of_an_assessment_it_is_not_in(world, index):
    need, method, url, kw = routes(world["X"])[index]
    before = snapshot_of_x(world["X"])
    r = world["bob"].request(method, url, **kw)
    assert r.status_code == 404, (url, r.status_code, r.text)
    assert snapshot_of_x(world["X"]) == before  # nothing was read into a response or changed


@pytest.mark.parametrize("index", range(len(ROUTE_IDS)), ids=ROUTE_IDS)
def test_admins_without_membership_see_no_answer_sheet_or_mark(world, index):
    need, method, url, kw = routes(world["X"])[index]
    r = world["admin"].request(method, url, **kw)
    if "/members" in url:
        assert r.status_code == 200  # admins manage members
    else:
        assert r.status_code == 404, (url, r.status_code)


@pytest.mark.parametrize("index", range(len(ROUTE_IDS)), ids=ROUTE_IDS)
def test_graders_may_view_and_grade_but_not_manage_and_publish_only_when_granted(world, index):
    need, method, url, kw = routes(world["X"])[index]
    gina = world["gina"].request(method, url, **kw)
    if need in ("view", "grade"):
        assert gina.status_code not in (401, 403, 404), (url, gina.status_code, gina.text)
    else:
        assert gina.status_code == 403, (url, gina.status_code)
    if need == "publish":
        accept_all(world["alice"], world["X"])
        assert world["pat"].request(method, url, **kw).status_code == 200


def test_ids_from_one_assessment_cannot_be_used_through_another(world):
    """Bob owns Y; X's subquestion through Y's URL is still X's, and stays hidden."""
    x, y = world["X"], world["Y"]
    r = world["bob"].request("PATCH", f"/assessments/{y['id']}/subquestions/{x['subquestion']}", json={"text": "?"})
    assert r.status_code == 404


def test_each_faculty_account_lists_only_its_assessments_with_its_role(world):
    def listed(who):
        return {a["title"]: (a.get("my_role"), a.get("can_publish")) for a in world[who].get("/assessments").json()}
    assert listed("alice") == {"Quiz X": ("owner", True)}
    assert listed("bob") == {"Quiz Y": ("owner", True)}
    assert listed("gina") == {"Quiz X": ("grader", False)}
    assert listed("pat") == {"Quiz X": ("grader", True)}
    assert set(listed("admin")) == {"Quiz X", "Quiz Y"}


def test_an_assessment_from_before_accounts_has_no_owner_until_an_admin_assigns_one(world):
    with new_session() as db:  # as made with the shared key, before accounts: no member row
        a = str(materials_service.create_assessment(db, subject_code="OS", subject_name="OS", title="Old",
                                                    actor="Dr. Rao").id)
        db.commit()
    assert world["alice"].get(f"/assessments/{a}").status_code == 404  # no guessing who owns it
    assert world["alice"].post(f"/assessments/{a}/members",
                               json={"email": "alice@example.test", "role": "owner"}).status_code == 404
    r = world["admin"].post(f"/assessments/{a}/members", json={"email": "Alice@Example.test", "role": "owner"})
    assert r.status_code == 200 and r.json()["role"] == "owner"
    assert world["alice"].get(f"/assessments/{a}").status_code == 200
    with new_session() as db:
        row = db.query(m.AuditLog).filter_by(action="member.added", entity_id=a).one()
        assert row.actor_user_id == world["ids"]["admin"] and row.payload["role"] == "owner"


# ---------- membership changes ----------
def test_owners_manage_graders_but_only_admins_manage_owners(world):
    x = world["X"]["id"]
    alice, admin = world["alice"], world["admin"]
    assert alice.post(f"/assessments/{x}/members", json={"email": "bob@example.test", "role": "owner"}).status_code == 403
    alice_id, gina_id = world["ids"]["alice"], world["ids"]["gina"]
    assert alice.request("DELETE", f"/assessments/{x}/members/{alice_id}").status_code == 403
    assert world["gina"].post(f"/assessments/{x}/members",
                              json={"email": "bob@example.test", "role": "grader"}).status_code == 403
    assert world["gina"].request("DELETE", f"/assessments/{x}/members/{gina_id}").status_code == 403
    r = alice.post(f"/assessments/{x}/members", json={"email": "gina@example.test", "role": "grader", "can_publish": True})
    assert r.status_code == 200 and r.json()["can_publish"] is True
    assert admin.post(f"/assessments/{x}/members", json={"email": "bob@example.test", "role": "owner"}).status_code == 200
    assert admin.request("DELETE", f"/assessments/{x}/members/{alice_id}").status_code == 200
    assert alice.get(f"/assessments/{x}").status_code == 404


@pytest.mark.parametrize("email", ["admin@example.test", "sam@example.test", "nobody@example.test", "inactive@example.test"])
def test_only_active_faculty_accounts_can_become_members(world, email):
    make_user(email="inactive@example.test", role="faculty", active=False)
    r = world["alice"].post(f"/assessments/{world['X']['id']}/members", json={"email": email, "role": "grader"})
    assert r.status_code == 422


def test_removing_a_grader_or_deactivating_them_ends_their_access_at_once(world):
    x = world["X"]
    gina, pat = world["gina"], world["pat"]
    assert gina.get(f"/submissions/{x['submission']}").status_code == 200
    assert world["alice"].request("DELETE", f"/assessments/{x['id']}/members/{world['ids']['gina']}").status_code == 200
    assert gina.get(f"/submissions/{x['submission']}").status_code == 404
    assert pat.get(f"/submissions/{x['submission']}").status_code == 200
    assert world["admin"].post(f"/auth/admin/users/{world['ids']['pat']}/deactivate").status_code == 200
    assert pat.get(f"/submissions/{x['submission']}").status_code == 401
    with new_session() as db:
        assert db.query(m.AuditLog).filter_by(action="member.removed").one().actor_user_id == world["ids"]["alice"]


def test_an_old_key_cannot_grant_access_to_accounts(world, monkeypatch):
    monkeypatch.setenv("FACULTY_API_KEY", OLD_KEY)
    r = TestClient(app).post(f"/assessments/{world['Y']['id']}/members",
                             json={"email": "alice@example.test", "role": "owner"},
                             headers={"Authorization": f"Bearer {OLD_KEY}"})
    assert r.status_code == 401
    assert world["alice"].get(f"/assessments/{world['Y']['id']}").status_code == 404


def test_admins_cannot_create_assessments_and_students_cannot_do_faculty_work(world):
    r = world["admin"].post("/assessments", json={"subject_code": "X", "subject_name": "X", "title": "X"})
    assert r.status_code == 403
    x = world["X"]
    assert world["sam"].get(f"/submissions/{x['submission']}").status_code == 403
    assert world["sam"].post(f"/responses/{x['responses'][0]}/review", json={"action": "ACCEPT"}).status_code == 403
    assert world["sam"].get("/assessments").status_code == 403


# ---------- students ----------
def test_students_see_only_their_own_published_results(world):
    x, y = world["X"], world["Y"]
    assert world["sam"].get("/students/me/results").json() == []  # not yet published
    accept_all(world["alice"], x)
    assert world["alice"].post(f"/submissions/{x['submission']}/publish").status_code == 200
    accept_all(world["bob"], y)
    assert world["bob"].post(f"/submissions/{y['submission']}/publish").status_code == 200
    assert [r["assessment"] for r in world["sam"].get("/students/me/results").json()] == ["Quiz X"]
    assert [r["assessment"] for r in world["sue"].get("/students/me/results").json()] == ["Quiz Y"]
    # A roll-number header is ignored for an account: identity comes from the link made at registration.
    spoof = world["sam"].get("/students/me/results", headers={"X-Student-Roll": "R002"}).json()
    assert [r["assessment"] for r in spoof] == ["Quiz X"]
    make_user(email="unlinked@example.test", role="student")
    assert Account("unlinked@example.test").get("/students/me/results").json() == []


# ---------- audit and review ownership ----------
def test_reviews_and_audit_rows_record_the_account_and_ignore_a_claimed_reviewer_name(world):
    x = world["X"]
    rid = x["responses"][0]
    r = world["gina"].post(f"/responses/{rid}/review", json={"action": "ACCEPT"}, headers={"X-Reviewer": "Dr. Fake"})
    assert r.status_code == 200
    with new_session() as db:
        review = db.query(m.HumanReview).order_by(m.HumanReview.created_at.desc()).first()
        assert (review.reviewer, review.reviewer_user_id) == ("Gina", world["ids"]["gina"])
        row = db.query(m.AuditLog).filter_by(action="review.accept").order_by(m.AuditLog.created_at.desc()).first()
        assert (row.actor, row.actor_user_id) == ("Gina", world["ids"]["gina"])
        created = db.query(m.AuditLog).filter_by(action="assessment.created", entity_id=x["id"]).one()
        assert created.actor_user_id == world["ids"]["alice"]
    accept_all(world["alice"], x)
    world["pat"].post(f"/submissions/{x['submission']}/publish")
    with new_session() as db:
        row = db.query(m.AuditLog).filter_by(action="result.published").one()
        assert (row.actor, row.actor_user_id) == ("Pat", world["ids"]["pat"])


def test_reviews_from_before_accounts_keep_their_name_and_are_still_shown(world):
    rid = world["X"]["responses"][0]
    with new_session() as db:  # as recorded with the shared key: a name, no account
        db.add(m.HumanReview(response_id=uuid.UUID(rid), reviewer="Dr. Rao", action="ACCEPT", ai_marks=4,
                             final_marks=4, comment=""))
        db.commit()
    view = world["alice"].get(f"/submissions/{world['X']['submission']}").json()
    reviews = next(r for r in view["responses"] if r["id"] == rid)["reviews"]
    assert [r["reviewer"] for r in reviews] == ["Dr. Rao"]


def test_accounts_referenced_by_audit_rows_cannot_be_deleted(world):
    from sqlalchemy.exc import IntegrityError
    with new_session() as db:
        db.delete(db.get(m.User, world["ids"]["gina"]))
        with pytest.raises(IntegrityError):
            db.commit()


# ---------- older routes ----------
def test_material_types_are_for_any_faculty_account(world):
    assert world["gina"].get("/materials/types").status_code == 200
    assert world["admin"].get("/materials/types").status_code == 403
    assert world["sam"].get("/materials/types").status_code == 403


@pytest.mark.parametrize("who, expected", [("alice", 200), ("gina", 200), ("bob", 404), ("admin", 403)])
def test_ocr_and_segmentation_need_an_assessment_the_account_may_grade(world, who, expected):
    x = world["X"]["id"]
    acct = world[who]
    r = acct.post("/handwritten/segment", json={"text": "Q1. An answer", "assessment_id": x})
    assert r.status_code == expected
    r = acct.post("/handwritten/ocr", data={"assessment_id": x}, files={"image": ("s.png", png(3), "image/png")})
    assert r.status_code == expected


@pytest.mark.parametrize("assessment_id", [None, "", "free-text-assessment", str(uuid.uuid4())])
def test_accounts_cannot_use_free_text_or_unknown_assessment_ids_on_older_routes(world, assessment_id):
    body = {"text": "Q1. An answer"} | ({} if assessment_id is None else {"assessment_id": assessment_id})
    assert world["alice"].post("/handwritten/segment", json=body).status_code in (404, 422)
    assert world["alice"].get(f"/materials/status/{assessment_id or 'x'}").status_code in (404, 422)
    r = world["alice"].post("/evaluation/evaluate", json={"question_id": "Q1", "question": "q", "student_answer": "a",
                                                          "model_answer": "m", "rubric": {"max_score": 2},
                                                          **({} if assessment_id is None else {"assessment_id": assessment_id})})
    assert r.status_code in (404, 422)


def test_handwritten_evaluation_needs_ownership_and_uses_only_the_checked_assessment(world, monkeypatch):
    from backend.app.api import handwritten
    seen = {}

    def fake(data, specs, trace_owner):  # records what the evaluation would have used, then stops
        seen.update(ids={s.assessment_id for s in specs}, owner=trace_owner)
        raise RuntimeError("stop here")

    monkeypatch.setattr(handwritten, "evaluate_handwritten_image", fake)
    x, y = world["X"]["id"], world["Y"]["id"]
    q = '[{"question_id":"Q1","question":"q","model_answer":"m","rubric":{}}]'
    other = f'[{{"question_id":"Q1","question":"q","model_answer":"m","rubric":{{}},"assessment_id":"{y}"}}]'
    image = {"images": ("s.png", png(4), "image/png")}
    assert world["gina"].post("/handwritten/evaluate", data={"questions": q, "assessment_id": x}, files=image).status_code == 403
    assert world["bob"].post("/handwritten/evaluate", data={"questions": q, "assessment_id": x}, files=image).status_code == 404
    assert world["alice"].post("/handwritten/evaluate", data={"questions": other, "assessment_id": x},
                               files=image).status_code == 422  # a question naming Bob's assessment
    assert world["alice"].post("/handwritten/evaluate", data={"questions": q, "assessment_id": x},
                               files=image).status_code == 500  # the fake stopped it
    assert seen == {"ids": {x}, "owner": f"user:{world['ids']['alice']}"}


def test_material_approval_needs_ownership_and_is_audited(world):
    x = world["X"]["id"]
    body = {"assessment_id": x, "document_type": "notes", "filename": "n.txt", "content": "Some approved notes."}
    assert world["gina"].post("/materials/approve", json=body).status_code == 403
    assert world["bob"].post("/materials/approve", json=body).status_code == 404
    assert world["alice"].post("/materials/approve", json=body).status_code == 200
    assert world["bob"].get(f"/materials/status/{x}").status_code == 404
    assert world["gina"].get(f"/materials/status/{x}").status_code == 200
    with new_session() as db:
        assert db.query(m.AuditLog).filter_by(action="material.approved").one().actor_user_id == world["ids"]["alice"]


def _evaluate(who: Account, assessment_id: str) -> str:
    r = who.post("/evaluation/evaluate", json={"assessment_id": assessment_id, "question_id": "Q1",
                                               "question": "Define recursion.", "student_answer": "A function calling itself.",
                                               "model_answer": "A function that calls itself.", "rubric": {"max_score": 2}})
    assert r.status_code == 200, r.text
    return r.json()["evaluation_trace"]["trace_id"]


def test_one_faculty_account_cannot_see_another_accounts_evaluation_traces(world):
    x, y = world["X"]["id"], world["Y"]["id"]
    alices = _evaluate(world["alice"], x)
    bobs = _evaluate(world["bob"], y)
    assert world["alice"].get(f"/evaluation/trace/{alices}").status_code == 200
    assert world["bob"].get(f"/evaluation/trace/{alices}").status_code == 404
    assert world["alice"].get(f"/evaluation/trace/{bobs}").status_code == 404
    assert world["gina"].get(f"/evaluation/trace/{alices}").status_code == 200  # a member of X
    assert world["gina"].get(f"/evaluation/trace/{bobs}").status_code == 404
    assert orchestrator_service.trace_owner(alices) == (f"user:{world['ids']['alice']}", x)
    # A trace stored without an owner is shown to nobody, even with its assessment named.
    trace = orchestrator_service.get_trace(alices).model_copy(update={"trace_id": "unowned-trace"})
    orchestrator_service.store_trace(trace, assessment_id=x)
    assert world["alice"].get("/evaluation/trace/unowned-trace").status_code == 404
    # Removing Gina from X ends her access to X's traces too.
    world["alice"].request("DELETE", f"/assessments/{x}/members/{world['ids']['gina']}")
    assert world["gina"].get(f"/evaluation/trace/{alices}").status_code == 404


# ---------- every role, every route ----------
OUTSIDERS = {  # caller, the assessment it tries, what every route must answer
    "owner of the other assessment": ("bob", "X", 404),
    "grader of the other assessment": ("gina", "Y", 404),
    "publishing grader of the other assessment": ("pat", "Y", 404),
    "admin (not a member)": ("admin", "X", 404),
    "student of that assessment": ("sam", "X", 403),
    "student of the other assessment": ("sue", "X", 403),
    "anonymous": (None, "X", 401),
}


@pytest.mark.parametrize("outsider", list(OUTSIDERS))
def test_no_role_outside_an_assessment_reaches_any_of_its_routes_and_nothing_changes(world, outsider):
    name, target, expected = OUTSIDERS[outsider]
    x = world[target]
    caller = world[name] if name else None
    before = snapshot_of_x(x)
    for need, method, url, kw in routes(x):
        if name == "admin" and "/members" in url:
            continue  # admins manage members (tested above)
        r = caller.request(method, url, **kw) if caller else TestClient(app).request(method, url, **kw)
        assert r.status_code == expected, (outsider, method, url, r.status_code)
    assert snapshot_of_x(x) == before


# ---------- publishing rights ----------
def _publish(world, who):
    return world[who].post(f"/submissions/{world['X']['submission']}/publish").status_code


def _set(world, who, email, **body):
    return world[who].post(f"/assessments/{world['X']['id']}/members", json={"email": email, **body})


def test_only_the_owner_grants_publishing_and_revoking_takes_effect_at_once(world):
    accept_all(world["alice"], world["X"])
    assert _publish(world, "gina") == 403  # a grader without the right
    assert _set(world, "admin", "gina@example.test", role="grader", can_publish=True).status_code == 403
    assert _publish(world, "gina") == 403
    assert _set(world, "pat", "gina@example.test", role="grader", can_publish=True).status_code == 403  # graders cannot
    assert _set(world, "alice", "gina@example.test", role="grader", can_publish=True).status_code == 200
    assert _publish(world, "gina") == 200
    assert _set(world, "alice", "gina@example.test", role="grader", can_publish=False).status_code == 200
    assert _publish(world, "gina") == 403
    assert _set(world, "admin", "pat@example.test", role="grader", can_publish=False).status_code == 200  # admins revoke
    assert _publish(world, "pat") == 403


def test_changing_a_grader_without_naming_can_publish_keeps_it(world):
    r = _set(world, "admin", "pat@example.test", role="grader")
    assert r.status_code == 200 and r.json()["can_publish"] is True  # an admin edit never drops the owner's grant
    assert _set(world, "alice", "pat@example.test", role="grader").json()["can_publish"] is True


def test_an_owner_demoted_by_an_admin_loses_publishing(world):
    r = _set(world, "admin", "alice@example.test", role="grader")
    assert r.status_code == 200 and r.json()["can_publish"] is False
    accept_all(world["pat"], world["X"])
    assert _publish(world, "alice") == 403
    assert _set(world, "admin", "alice@example.test", role="grader", can_publish=True).status_code == 403


def test_every_permission_change_is_in_the_audit_log_with_before_and_after(world):
    x = world["X"]["id"]
    _set(world, "alice", "gina@example.test", role="grader", can_publish=True)
    _set(world, "alice", "gina@example.test", role="grader", can_publish=False)
    world["alice"].request("DELETE", f"/assessments/{x}/members/{world['ids']['gina']}")
    _set(world, "admin", "bob@example.test", role="owner")
    with new_session() as db:
        rows = [(r.action, r.actor_user_id, r.payload.get("user_id"), r.payload.get("can_publish"), r.payload.get("before"))
                for r in db.query(m.AuditLog).filter(m.AuditLog.action.like("member.%"), m.AuditLog.entity_id == x)
                .order_by(m.AuditLog.created_at)]
    ids = world["ids"]
    gina, bob = str(ids["gina"]), str(ids["bob"])
    assert rows[0] == ("member.added", ids["alice"], str(ids["alice"]), True, None)  # owner on creation
    assert rows[-4:] == [
        ("member.changed", ids["alice"], gina, True, {"role": "grader", "can_publish": False}),
        ("member.changed", ids["alice"], gina, False, {"role": "grader", "can_publish": True}),
        ("member.removed", ids["alice"], gina, False, None),
        ("member.added", ids["admin"], bob, True, None),
    ]
    # Members can read it in the assessment's audit trail; others cannot.
    trail = world["pat"].get(f"/assessments/{x}/audit").json()
    assert {"member.added", "member.changed", "member.removed"} <= {r["action"] for r in trail}
    assert world["bob"].get(f"/assessments/{world['Y']['id']}/audit").status_code == 200
    assert not any(r["action"].startswith("member.") and r.get("payload", {}).get("user_id") == gina
                   for r in world["bob"].get(f"/assessments/{world['Y']['id']}/audit").json())


def test_students_never_see_a_final_result_before_it_is_published(world):
    accept_all(world["alice"], world["X"])
    with new_session() as db:
        assert db.query(m.AssessmentResult).filter_by(status="FINAL").count() == 1
    assert world["sam"].get("/students/me/results").json() == []


def test_adding_the_same_member_twice_at_once_keeps_one_row(world):
    from concurrent.futures import ThreadPoolExecutor
    make_user(email="newcomer@example.test", role="faculty")
    with ThreadPoolExecutor(4) as ex:
        codes = list(ex.map(lambda _: _set(world, "alice", "Newcomer@Example.test", role="grader").status_code, range(4)))
    assert set(codes) <= {200, 409} and 200 in codes
    with new_session() as db:
        uid = db.query(m.User).filter_by(email="newcomer@example.test").one().id
        assert db.query(m.AssessmentMember).filter_by(user_id=uid).count() == 1
