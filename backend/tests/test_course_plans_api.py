"""Course plans through the API: outcomes, the CO-PO/PSO matrix, the attainment rule and the mapping of questions.

A plan belongs to one faculty member. Alice and Ben teach the same subject; Gina grades for Alice. Only the API is used,
except to add questions without reading a paper. Made-up people only. On SQLite, and on PostgreSQL when configured."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import course_plans
from backend.app.services.audit import Actor
from backend.tests.account_helpers import client, db_engine, fast_hashing, make_user  # noqa: F401 (fixtures)
from backend.tests.test_assessment_access import Account
from backend.tests.test_student_notices import _second_waits_for_first

RULE = {"target_percent": 55, "level1_percent": 40, "level2_percent": 65, "level3_percent": 85}  # made up


def new_assessment(who: Account, title: str, code: str = "CN") -> str:
    r = who.post("/assessments", json={"subject_code": code, "subject_name": f"Subject {code}", "title": title})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_questions(assessment_id: str, **maxima) -> dict:
    """{full id: id} of new questions, e.g. Q1a=4, Q2=6."""
    with new_session() as db:
        out = {}
        for full_id, max_marks in maxima.items():
            qid, key = (full_id[:-1], full_id[-1]) if full_id[-1].isalpha() else (full_id, "")
            q = db.query(m.Question).filter_by(assessment_id=uuid.UUID(assessment_id), qid=qid).first()
            if q is None:
                q = m.Question(assessment_id=uuid.UUID(assessment_id), qid=qid, approved=True)
                db.add(q)
                db.flush()
            sq = m.SubQuestion(question_id=q.id, key=key, full_id=full_id, text=f"Text of {full_id}?", max_marks=max_marks, approved=True)
            db.add(sq)
            db.flush()
            out[full_id] = str(sq.id)
        db.commit()
        return out


def subject_id(who: Account, code: str = "CN") -> str:
    return next(s["id"] for s in who.get("/course-plans").json()["subjects_without_plan"] if s["code"] == code)


def new_plan(who: Account, code: str = "CN") -> dict:
    r = who.post("/course-plans", json={"subject_id": subject_id(who, code)})
    assert r.status_code == 201, r.text
    return r.json()


def add_outcome(who: Account, plan: str, code: str, kind: str | None = None) -> str:
    body = {"code": code, "description": f"About {code}", **({"kind": kind} if kind else {})}
    r = who.post(f"/course-plans/{plan}/{'programme-outcomes' if kind else 'outcomes'}", json=body)
    assert r.status_code == 201, r.text
    return next(o["id"] for o in r.json()["programme_outcomes" if kind else "outcomes"] if o["code"] == code)


def map_question(who: Account, plan: str, question: str, outcome: str | None):
    return who.request("PATCH", f"/course-plans/{plan}/questions/{question}", json={"course_outcome_id": outcome})


def strength(who: Account, plan: str, co: str, po: str, value):
    return who.request("PATCH", f"/course-plans/{plan}/mappings",
                       json={"course_outcome_id": co, "programme_outcome_id": po, "strength": value})


def plan_audit() -> list:
    with new_session() as db:
        return [(r.action, r.payload) for r in db.query(m.AuditLog).filter_by(entity="course_plan").order_by(m.AuditLog.created_at)]


def stored() -> dict:
    """Every row of the course plan tables."""
    with new_session() as db:
        return {t: sorted(repr(tuple(r)) for r in db.execute(m.Base.metadata.tables[t].select()))
                for t in ("course_plans", "course_outcomes", "programme_outcomes", "outcome_mappings", "question_outcomes")}


@pytest.fixture()
def w(client):
    """Alice and Ben own an assessment each in CN; Gina grades Alice's. Alice has a plan with CO1, PO1 and one question."""
    x = {"ids": {}}
    for name, role in [("admin", "admin"), ("alice", "faculty"), ("ben", "faculty"), ("gina", "faculty"), ("sam", "student")]:
        x["ids"][name] = make_user(email=f"{name}@example.test", name=name.title(), role=role)
        x[name] = Account(f"{name}@example.test")
    x["A"], x["B"] = new_assessment(x["alice"], "Quiz A"), new_assessment(x["ben"], "Quiz B")
    x["qa"], x["qb"] = add_questions(x["A"], Q1a=4, Q1b=2), add_questions(x["B"], Q1=5)
    assert x["alice"].post(f"/assessments/{x['A']}/members", json={"email": "gina@example.test", "role": "grader"}).status_code == 200
    x["plan"] = new_plan(x["alice"])["id"]
    x["co"], x["po"] = add_outcome(x["alice"], x["plan"], "CO1"), add_outcome(x["alice"], x["plan"], "PO1", "PO")
    return x


def view(w, who="alice") -> dict:
    return w[who].get(f"/course-plans/{w['plan']}").json()


# ---------- the plan ----------
def test_a_new_plan_is_empty_and_has_no_rule(client):
    make_user(email="alice@example.test")
    alice = Account("alice@example.test")
    assert alice.get("/course-plans").json() == {"plans": [], "subjects_without_plan": []}
    new_assessment(alice, "Quiz")
    listed = alice.get("/course-plans").json()["subjects_without_plan"]
    assert [(s["code"], s["name"]) for s in listed] == [("CN", "Subject CN")]
    plan = new_plan(alice)
    assert plan == {"id": plan["id"], "subject": listed[0], "academic_year": None, "semester": None, "programme_id": None, "po_method": None,
                    "co_target_level": None, "po_target_level": None, "weights": {}, "left_out": [], "rule": None, "outcomes": [], "programme_outcomes": [], "mappings": []}
    assert alice.get(f"/course-plans/{plan['id']}").json() == plan
    assert alice.get("/course-plans").json() == {
        "plans": [{"id": plan["id"], "subject": listed[0], "academic_year": None, "semester": None, "outcomes": 0, "rule_set": False}], "subjects_without_plan": []}


def test_a_plan_needs_a_subject_the_caller_owns_an_assessment_in_and_exists_once(w):
    other = new_assessment(w["ben"], "OS quiz", code="OS")
    os_subject = subject_id(w["ben"], "OS")
    cn = view(w)["subject"]["id"]
    for who, subject in [("alice", os_subject), ("gina", cn), ("alice", str(uuid.uuid4())), ("alice", "nonsense")]:
        r = w[who].post("/course-plans", json={"subject_id": subject})
        assert (r.status_code, r.json()["detail"]) == (404, "Subject not found")
    assert w["alice"].post("/course-plans", json={"subject_id": cn}).status_code == 409
    assert other and w["gina"].get("/course-plans").json() == {"plans": [], "subjects_without_plan": []}
    assert new_plan(w["ben"])["id"] != w["plan"]  # the same subject, a plan of his own


def writes(w) -> list:
    p = f"/course-plans/{w['plan']}"
    outcome = {"code": "X9", "description": "Changed"}
    return [
        ("DELETE", p, None), ("PATCH", f"{p}/rule", RULE), ("DELETE", f"{p}/rule", None),
        ("POST", f"{p}/outcomes", outcome), ("PATCH", f"{p}/outcomes/{w['co']}", outcome), ("DELETE", f"{p}/outcomes/{w['co']}", None),
        ("POST", f"{p}/programme-outcomes", {**outcome, "kind": "PO"}), ("PATCH", f"{p}/programme-outcomes/{w['po']}", outcome),
        ("DELETE", f"{p}/programme-outcomes/{w['po']}", None),
        ("PATCH", f"{p}/mappings", {"course_outcome_id": w["co"], "programme_outcome_id": w["po"], "strength": 1}),
        ("PATCH", f"{p}/questions/{w['qa']['Q1a']}", {"course_outcome_id": w["co"]}),
    ]


def test_nobody_but_its_owner_reads_or_changes_a_plan(w):
    new_plan(w["ben"])  # having one of the same subject gives no access to hers
    map_question(w["alice"], w["plan"], w["qa"]["Q1b"], w["co"])
    before, log = stored(), plan_audit()
    reads = [("GET", f"/course-plans/{w['plan']}{part}", None) for part in ("", "/questions", "/attainment")]
    for method, url, body in reads + writes(w):
        for who, status in [("ben", 404), ("gina", 404), ("admin", 403), ("sam", 403)]:
            r = w[who].request(method, url, json=body)
            assert r.status_code == status, (who, method, url, r.text)
            if status == 404:
                assert r.json() == {"detail": "Course plan not found"}
    assert (stored(), plan_audit()) == (before, log)
    for method, url, body in reads:
        assert w["alice"].request(method, url).status_code == 200


def test_a_plan_that_does_not_exist_looks_like_someone_elses(w):
    for plan in (str(uuid.uuid4()), "nonsense"):
        r = w["alice"].get(f"/course-plans/{plan}")
        assert (r.status_code, r.json()["detail"]) == (404, "Course plan not found")


def test_a_deleted_plan_is_gone_and_can_be_made_again(w):
    map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"])
    assert w["alice"].request("DELETE", f"/course-plans/{w['plan']}").json() == {"deleted": True}
    assert not any(stored().values())
    assert w["alice"].get(f"/course-plans/{w['plan']}").status_code == 404
    assert new_plan(w["alice"])["outcomes"] == []


# ---------- outcomes ----------
def test_outcomes_are_listed_by_code_with_co2_before_co10_and_po_before_pso(w):
    for code in ("CO10", "CO2"):
        add_outcome(w["alice"], w["plan"], code)
    for code, kind in (("PSO1", "PSO"), ("PO12", "PO"), ("PO3", "PO")):
        add_outcome(w["alice"], w["plan"], code, kind)
    plan = view(w)
    assert [o["code"] for o in plan["outcomes"]] == ["CO1", "CO2", "CO10"]
    assert [(o["kind"], o["code"]) for o in plan["programme_outcomes"]] == [("PO", "PO1"), ("PO", "PO3"), ("PO", "PO12"), ("PSO", "PSO1")]


@pytest.mark.parametrize("part, item", [("outcomes", "co"), ("programme-outcomes", "po")])
def test_a_code_in_use_is_refused_whatever_its_case(w, part, item):
    kind = {"kind": "PSO"} if item == "po" else {}
    url, code = f"/course-plans/{w['plan']}/{part}", {"co": "CO", "po": "PO"}[item]
    before = stored()
    for same in (f"{code}1", f" {code.lower()}1 ", f"{code}１"):
        r = w["alice"].post(url, json={"code": same, "description": "Another", **kind})
        assert r.status_code == 409 and "already" in r.json()["detail"], r.text
    assert stored() == before
    second = add_outcome(w["alice"], w["plan"], f"{code}2", "PO" if item == "po" else None)
    assert w["alice"].request("PATCH", f"{url}/{second}", json={"code": f"{code}1"}).status_code == 409
    assert w["alice"].request("PATCH", f"{url}/{w[item]}", json={"code": f"{code.lower()}1"}).status_code == 200  # its own


@pytest.mark.parametrize("change", [
    {"code": ""}, {"code": "  "}, {"code": "\u200b"}, {"code": "C" * 21}, {"code": "CO\x00"}, {"code": "\ufdfa" * 20}, {"code": None},
    {"description": ""}, {"description": "\u200b \n"}, {"description": "a\x00b"}, {"description": "\ud800"}, {"description": "d" * 2001},
    {"description": None}])
def test_an_outcome_needs_a_short_code_and_a_description(w, change):
    before, url = stored(), f"/course-plans/{w['plan']}"
    body = {"code": "CO7", "description": "Fine", **change}
    import json as js
    headers = {"Content-Type": "application/json"}
    for method, path, more in [("POST", "/outcomes", {}), ("POST", "/programme-outcomes", {"kind": "PO"})]:
        assert w["alice"].request(method, url + path, content=js.dumps({**body, **more}), headers=headers).status_code == 422
    for path in (f"/outcomes/{w['co']}", f"/programme-outcomes/{w['po']}"):
        assert w["alice"].request("PATCH", url + path, content=js.dumps(change), headers=headers).status_code == 422
    assert stored() == before


def test_a_programme_outcome_is_a_po_or_a_pso(w):
    url = f"/course-plans/{w['plan']}/programme-outcomes"
    assert w["alice"].post(url, json={"code": "X", "description": "D", "kind": "CO"}).status_code == 422
    r = w["alice"].request("PATCH", f"{url}/{w['po']}", json={"kind": "PSO"})
    assert r.json()["programme_outcomes"] == [{"id": w["po"], "kind": "PSO", "code": "PO1", "description": "About PO1"}]


def test_an_outcome_of_another_plan_cannot_be_reached_through_ones_own(w):
    theirs = new_plan(w["ben"])["id"]
    co, po = add_outcome(w["ben"], theirs, "CO1"), add_outcome(w["ben"], theirs, "PO1", "PO")
    before, p = stored(), f"/course-plans/{w['plan']}"
    for url in (f"{p}/outcomes/{co}", f"{p}/programme-outcomes/{po}", f"{p}/outcomes/{w['po']}", f"{p}/outcomes/nonsense"):
        for method, body in (("PATCH", {"code": "X"}), ("DELETE", None)):
            r = w["alice"].request(method, url, json=body)
            assert (r.status_code, r.json()["detail"]) == (404, "Outcome not found")
    assert stored() == before


# ---------- the matrix ----------
def test_a_mapping_is_set_changed_and_removed(w):
    for value in (1, 3, 2):
        r = strength(w["alice"], w["plan"], w["co"], w["po"], value)
        assert r.status_code == 200
        assert r.json()["mappings"] == [{"course_outcome_id": w["co"], "programme_outcome_id": w["po"], "strength": value}]
    for _ in range(2):  # removing what is not there is no error
        assert strength(w["alice"], w["plan"], w["co"], w["po"], None).json()["mappings"] == []


@pytest.mark.parametrize("value", [0, 4, -1, 1.5, "2", True])
def test_a_strength_is_1_2_or_3(w, value):
    assert strength(w["alice"], w["plan"], w["co"], w["po"], value).status_code == 422
    assert view(w)["mappings"] == []


def test_a_mapping_across_two_plans_is_refused(w):
    theirs = new_plan(w["ben"])["id"]
    co, po = add_outcome(w["ben"], theirs, "CO1"), add_outcome(w["ben"], theirs, "PO1", "PO")
    before = stored()
    for a, b in [(w["co"], po), (co, w["po"]), (co, po), (w["po"], w["co"])]:
        for value in (1, None):
            assert strength(w["alice"], w["plan"], a, b, value).status_code == 404
    assert stored() == before


def test_deleting_an_outcome_takes_its_mappings_and_unmaps_its_questions(w):
    strength(w["alice"], w["plan"], w["co"], w["po"], 2)
    assert map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"]).status_code == 200
    assert view(w)["outcomes"][0]["questions"] == 1
    r = w["alice"].request("DELETE", f"/course-plans/{w['plan']}/outcomes/{w['co']}")
    assert r.status_code == 200 and r.json()["outcomes"] == [] and r.json()["mappings"] == []
    questions = w["alice"].get(f"/course-plans/{w['plan']}/questions").json()["assessments"][0]["questions"]
    assert [q["course_outcome_id"] for q in questions] == [None, None]
    assert w["alice"].request("DELETE", f"/course-plans/{w['plan']}/programme-outcomes/{w['po']}").json()["programme_outcomes"] == []


# ---------- the rule ----------
def test_the_rule_is_entered_whole_changed_and_cleared(w):
    url = f"/course-plans/{w['plan']}/rule"
    assert w["alice"].request("PATCH", url, json=RULE).json()["rule"] == RULE
    other = {"target_percent": 100, "level1_percent": 0.5, "level2_percent": 50, "level3_percent": 100}
    assert w["alice"].request("PATCH", url, json=other).json()["rule"] == other
    assert w["alice"].get("/course-plans").json()["plans"][0]["rule_set"] is True
    assert w["alice"].request("DELETE", url).json()["rule"] is None


@pytest.mark.parametrize("change", [
    {"target_percent": 0}, {"target_percent": 100.1}, {"level1_percent": 0}, {"level1_percent": 65}, {"level2_percent": 85},
    {"level3_percent": 100.5}, {"level2_percent": 30}, {"target_percent": None}, {"level2_percent": "65"}, {"level2_percent": True},
    {"level3_percent": ...}])
def test_half_a_rule_or_one_out_of_order_is_refused(w, change):
    body = {k: v for k, v in {**RULE, **change}.items() if v is not ...}
    assert w["alice"].request("PATCH", f"/course-plans/{w['plan']}/rule", json=body).status_code == 422
    assert view(w)["rule"] is None


# ---------- questions ----------
def test_questions_are_listed_per_assessment_in_paper_order_and_mapped_one_by_one(w):
    add_questions(w["A"], Q10=1, Q2=None)
    second = new_assessment(w["alice"], "Quiz A2")
    r = map_question(w["alice"], w["plan"], w["qa"]["Q1b"], w["co"])
    assert r.status_code == 200 and r.json() == w["alice"].get(f"/course-plans/{w['plan']}/questions").json()
    a, b = r.json()["assessments"]
    assert (a["title"], [(q["question"], q["max_marks"], q["course_outcome_id"]) for q in a["questions"]]) == (
        "Quiz A", [("Q1a", 4, None), ("Q1b", 2, w["co"]), ("Q2", None, None), ("Q10", 1, None)])
    assert a["questions"][0]["text"] == "Text of Q1a?"
    assert b == {"id": second, "title": "Quiz A2", "questions": []}
    co2 = add_outcome(w["alice"], w["plan"], "CO2")
    moved = map_question(w["alice"], w["plan"], w["qa"]["Q1b"], co2).json()
    assert moved["assessments"][0]["questions"][1]["course_outcome_id"] == co2
    assert map_question(w["alice"], w["plan"], w["qa"]["Q1b"], None).json()["assessments"][0]["questions"][1]["course_outcome_id"] is None
    assert w["alice"].request("PATCH", f"/course-plans/{w['plan']}/questions/{w['qa']['Q1b']}", json={}).status_code == 422


def test_only_questions_the_plan_covers_can_be_mapped(w):
    other_subject = add_questions(new_assessment(w["alice"], "OS quiz", code="OS"), Q1=3)["Q1"]
    before = stored()
    for question in (w["qb"]["Q1"], other_subject, str(uuid.uuid4()), "nonsense"):
        r = map_question(w["alice"], w["plan"], question, w["co"])
        assert (r.status_code, r.json()["detail"]) == (404, "Question not found")
    theirs = add_outcome(w["ben"], new_plan(w["ben"])["id"], "CO1")
    before = stored()
    r = map_question(w["alice"], w["plan"], w["qa"]["Q1a"], theirs)
    assert (r.status_code, r.json()["detail"]) == (404, "Outcome not found")
    assert stored() == before


def set_role(w, assessment: str, email: str, role: str) -> None:
    r = w["admin"].post(f"/assessments/{assessment}/members", json={"email": email, "role": role})
    assert r.status_code == 200, r.text


def test_two_owners_map_the_same_question_each_in_their_own_plan(w):
    set_role(w, w["A"], "ben@example.test", "owner")
    theirs = new_plan(w["ben"])["id"]
    co9 = add_outcome(w["ben"], theirs, "CO9")
    q = w["qa"]["Q1a"]
    assert map_question(w["alice"], w["plan"], q, w["co"]).status_code == 200
    assert map_question(w["ben"], theirs, q, co9).status_code == 200
    mapped = {who: {x["id"]: x["course_outcome_id"] for a in w[who].get(f"/course-plans/{plan}/questions").json()["assessments"]
                    for x in a["questions"]}[q] for who, plan in (("alice", w["plan"]), ("ben", theirs))}
    assert mapped == {"alice": w["co"], "ben": co9}


def test_an_owner_made_a_grader_loses_the_assessment_from_the_plan_at_once(w):
    q = w["qa"]["Q1a"]
    map_question(w["alice"], w["plan"], q, w["co"])
    set_role(w, w["A"], "alice@example.test", "grader")
    assert w["alice"].get(f"/course-plans/{w['plan']}/questions").json() == {"assessments": []}
    assert view(w)["outcomes"][0]["questions"] == 0
    assert map_question(w["alice"], w["plan"], q, None).status_code == 404
    set_role(w, w["A"], "alice@example.test", "owner")  # as the contract says, the mapping was kept
    assert view(w)["outcomes"][0]["questions"] == 1


# ---------- audit ----------
def test_every_change_is_recorded_with_the_value_before_and_after_and_a_repeat_is_not(w):
    p, alice = f"/course-plans/{w['plan']}", w["alice"]
    start = len(plan_audit())
    for _ in range(2):  # the second time nothing changes
        assert alice.request("PATCH", f"{p}/outcomes/{w['co']}", json={"code": "CO1", "description": "Better"}).status_code == 200
        assert strength(alice, w["plan"], w["co"], w["po"], 2).status_code == 200
        assert map_question(alice, w["plan"], w["qa"]["Q1a"], w["co"]).status_code == 200
        assert alice.request("PATCH", f"{p}/rule", json=RULE).status_code == 200
    question = {"assessment_id": w["A"], "question": "Q1a"}
    assert plan_audit()[start:] == [
        ("course_plan.outcome_changed", {"outcome": "CO1", "changes": {"description": {"from": "About CO1", "to": "Better"}}}),
        ("course_plan.mapping_changed", {"outcome": "CO1", "programme_outcome": "PO1", "from": None, "to": 2}),
        ("course_plan.question_mapped", {**question, "from": None, "to": "CO1"}),
        ("course_plan.rule_changed", {"from": None, "to": RULE})]
    start = len(plan_audit())
    alice.request("DELETE", f"{p}/rule")
    alice.request("DELETE", f"{p}/rule")
    alice.request("DELETE", f"{p}/outcomes/{w['co']}")
    alice.request("DELETE", f"{p}/programme-outcomes/{w['po']}")
    alice.request("DELETE", p)
    assert plan_audit()[start:] == [
        ("course_plan.rule_changed", {"from": RULE, "to": None}),
        ("course_plan.outcome_removed", {"outcome": "CO1", "description": "Better", "mappings": {"PO1": 2}, "questions": [question]}),
        ("course_plan.programme_outcome_removed", {"kind": "PO", "outcome": "PO1", "description": "About PO1", "mappings": {}}),
        ("course_plan.deleted", {"subject": "CN", "rule": None, "outcomes": {}, "programme_outcomes": {}, "mappings": [], "questions": []})]
    with new_session() as db:
        assert {r.actor_user_id for r in db.query(m.AuditLog).filter_by(entity="course_plan")} == {w["ids"]["alice"]}


def test_a_refused_change_is_not_recorded_and_the_team_does_not_see_the_plan_in_its_audit(w):
    start = plan_audit()
    alice, p = w["alice"], f"/course-plans/{w['plan']}"
    alice.post(f"{p}/outcomes", json={"code": "co1", "description": "D"})
    alice.request("PATCH", f"{p}/rule", json={**RULE, "level1_percent": 90})
    map_question(alice, w["plan"], w["qb"]["Q1"], w["co"])
    assert plan_audit() == start
    seen = w["gina"].get(f"/assessments/{w['A']}/audit").json()
    assert seen and not [r for r in seen if r["entity"] == "course_plan"]


# ---------- at the same moment ----------
def alices(w) -> Actor:
    return Actor("Alice", w["ids"]["alice"])


def test_two_edits_of_one_plan_at_once_run_one_after_the_other(w):
    first = {"target_percent": 10.0, "level1_percent": 20.0, "level2_percent": 30.0, "level3_percent": 40.0}
    r = _second_waits_for_first(lambda db: course_plans.set_rule(db, w["plan"], alices(w), first),
                                lambda: w["alice"].request("PATCH", f"/course-plans/{w['plan']}/rule", json=RULE))
    assert r.status_code == 200 and view(w)["rule"] == RULE
    assert plan_audit()[-1] == ("course_plan.rule_changed", {"from": first, "to": RULE})  # it saw the first one's values


def test_a_code_taken_a_moment_ago_is_refused(w):
    r = _second_waits_for_first(lambda db: course_plans.add_outcome(db, w["plan"], alices(w), "CO5", "First"),
                                lambda: w["alice"].post(f"/course-plans/{w['plan']}/outcomes", json={"code": "co5", "description": "Second"}))
    assert r.status_code == 409
    assert [o["description"] for o in view(w)["outcomes"]] == ["About CO1", "First"]


def test_a_question_mapped_to_an_outcome_removed_a_moment_ago_is_refused(w):
    r = _second_waits_for_first(lambda db: course_plans.remove_outcome(db, w["plan"], alices(w), w["co"]),
                                lambda: map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"]))
    assert (r.status_code, r.json()["detail"]) == (404, "Outcome not found")


def test_one_plan_is_made_by_many_requests_at_once(w):
    subject = subject_id(w["ben"])
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: w["ben"].post("/course-plans", json={"subject_id": subject}).status_code, range(6)))
    assert sorted(codes) == [201] + [409] * 5
    assert len(w["ben"].get("/course-plans").json()["plans"]) == 1


def test_many_different_edits_at_once_all_stay(w):
    calls = [lambda c=c: w["alice"].post(f"/course-plans/{w['plan']}/outcomes", json={"code": f"CO{c}", "description": "D"}) for c in range(2, 7)]
    calls += [lambda: map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"]),
              lambda: strength(w["alice"], w["plan"], w["co"], w["po"], 3)]
    with ThreadPoolExecutor(7) as pool:
        assert {r.status_code for r in pool.map(lambda call: call(), calls)} <= {200, 201}
    plan = view(w)
    assert [o["code"] for o in plan["outcomes"]] == [f"CO{c}" for c in range(1, 7)]
    assert plan["outcomes"][0]["questions"] == 1 and plan["mappings"][0]["strength"] == 3


def test_a_mapping_that_appears_while_the_plan_is_read_does_not_break_the_answer(w, db_engine):
    """The plan is read in several queries. Another request adds an outcome and its mapping between two of them."""
    done = []

    def add_between(_conn, _cursor, statement, *_):
        if "FROM outcome_mappings" in statement and not done:
            done.append(True)
            with new_session() as db:
                po = m.ProgrammeOutcome(plan_id=uuid.UUID(w["plan"]), kind="PO", code="PO2", description="New")
                db.add(po)
                db.flush()
                db.add(m.OutcomeMapping(course_outcome_id=uuid.UUID(w["co"]), programme_outcome_id=po.id, strength=1))
                db.commit()
    sa.event.listen(db_engine, "before_cursor_execute", add_between)
    try:
        plan = view(w)
    finally:
        sa.event.remove(db_engine, "before_cursor_execute", add_between)
    assert done and [o["code"] for o in plan["programme_outcomes"]] == ["PO1"] and plan["mappings"] == []
    assert len(view(w)["mappings"]) == 1
