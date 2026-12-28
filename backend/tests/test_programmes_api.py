"""Programmes, terms and the choice of the PO/PSO method through the API. Alice, Ben and Gina as in test_course_plans_api.
Made-up people, terms and programmes only. On SQLite, and on PostgreSQL when configured."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_course_plans_api import add_questions, map_question, new_assessment, new_plan, plan_audit, view, w  # noqa: F401 (fixture)

COMPUTER = {"institution": "Example College", "department": "Computer", "name": "B.E. Computer"}


def new_programme(who, **changes) -> str:
    r = who.post("/programmes", json={**COMPUTER, **changes})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def change(w, part: str, body: dict, who="alice", plan="plan"):
    return w[who].request("PATCH", f"/course-plans/{w[plan]}/{part}", json=body)


def term(year=None, semester=None) -> dict:
    return {"academic_year": year, "semester": semester}


def set_term(w, assessment: str, year=None, semester=None, who="alice"):
    return w[who].request("PATCH", f"/assessments/{assessment}/term", json=term(year, semester))


def covers(w) -> list:
    return [a["title"] for a in w["alice"].get(f"/course-plans/{w['plan']}/questions").json()["assessments"]]


def rows(entity: str) -> list:
    with new_session() as db:
        return [(r.action, r.payload) for r in db.query(m.AuditLog).filter_by(entity=entity).order_by(m.AuditLog.created_at)]


# ---------- terms ----------
def test_a_plan_covers_the_assessments_of_its_term_and_names_the_ones_it_leaves_out(w):
    second = new_assessment(w["alice"], "Quiz A2")
    assert covers(w) == ["Quiz A", "Quiz A2"] and view(w)["left_out"] == []  # no term on either side: as before terms existed
    assert set_term(w, second, "2026-27", "Sem 1").json() == term("2026-27", "Sem 1")
    assert covers(w) == ["Quiz A"]
    assert view(w)["left_out"] == [{"id": second, "title": "Quiz A2", **term("2026-27", "Sem 1")}]
    r = change(w, "term", term(" 2026-27", "SEM  1"))
    assert r.status_code == 200 and r.json()["left_out"] == [{"id": w["A"], "title": "Quiz A", **term()}]
    assert covers(w) == ["Quiz A2"]
    assert change(w, "term", term("2026-27")).json()["semester"] is None and covers(w) == []  # half the term is another term
    assert change(w, "term", term()).status_code == 200 and covers(w) == ["Quiz A"]


def test_a_mapping_rests_while_its_question_is_in_another_term(w):
    map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"])
    set_term(w, w["A"], "Y1")
    assert view(w)["outcomes"][0]["questions"] == 0
    assert map_question(w["alice"], w["plan"], w["qa"]["Q1a"], None).status_code == 404
    set_term(w, w["A"])
    assert view(w)["outcomes"][0]["questions"] == 1


def test_a_subject_taught_in_two_terms_has_two_plans_and_one_term_only_one(w):
    subject = view(w)["subject"]["id"]
    make = lambda **t: w["alice"].post("/course-plans", json={"subject_id": subject, **t})  # noqa: E731
    first = make(academic_year="2026-27", semester="Sem 1")
    assert (first.status_code, first.json()["academic_year"], first.json()["semester"]) == (201, "2026-27", "Sem 1")
    again = make(academic_year="2026-27", semester="sem 1")
    assert (again.status_code, again.json()["detail"]) == (409, "You already have a course plan for CN in 2026-27, Sem 1. Nothing was changed.")
    assert make().status_code == 409 and make(academic_year="", semester=" ").status_code == 409  # nothing entered is no term
    assert change(w, "term", term("2026-27", "Sem 1")).status_code == 409 and view(w)["academic_year"] is None
    assert [(p["academic_year"], p["semester"]) for p in w["alice"].get("/course-plans").json()["plans"]] == [(None, None), ("2026-27", "Sem 1")]


@pytest.mark.parametrize("value", ["x" * 31, "a\nb", "\u200b", "ﷺ" * 20, "\x07", 2026])
def test_a_term_is_short_visible_text(w, value):
    for r in (change(w, "term", term(value)), change(w, "term", term(None, value)), set_term(w, w["A"], value),
              w["alice"].post("/course-plans", json={"subject_id": view(w)["subject"]["id"], "semester": value})):
        assert r.status_code == 422, r.text
    assert change(w, "term", {"semester": "Sem 1"}).status_code == 422  # both parts are said
    assert view(w)["academic_year"] is None and view(w)["semester"] is None


def test_only_an_owner_sets_the_term_of_an_assessment_and_it_is_recorded_once(w):
    for who, status in (("gina", 403), ("ben", 404), ("admin", 404), ("sam", 403)):
        assert set_term(w, w["A"], "Y1", who=who).status_code == status
    for _ in range(2):
        assert set_term(w, w["A"], "Y1", "S1").status_code == 200
    changes = [p for action, p in rows("assessment") if action == "assessment.term_changed"]
    assert changes == [{"from": term(), "to": term("Y1", "S1")}]
    assert w["alice"].get(f"/assessments/{w['A']}").json()["academic_year"] == "Y1"
    assert [a["semester"] for a in w["alice"].get("/assessments").json()] == ["S1"]


# ---------- programmes ----------
def test_a_programme_is_created_changed_and_deleted_and_exists_once(w):
    one = new_programme(w["alice"])
    assert w["alice"].get("/programmes").json() == {"programmes": [{"id": one, **COMPUTER, "plans": 0}]}
    again = w["alice"].post("/programmes", json={**COMPUTER, "name": " b.e.  computer"})
    assert (again.status_code, again.json()["detail"]) == (409, "You already have this programme. Nothing was changed.")
    two = new_programme(w["alice"], name="B.E. Electronics")
    assert w["alice"].request("PATCH", f"/programmes/{two}", json={"name": "B.E. Computer"}).status_code == 409
    for _ in range(2):
        assert w["alice"].request("PATCH", f"/programmes/{two}", json={"department": "Electronics"}).json()["department"] == "Electronics"
    assert w["alice"].request("PATCH", f"/programmes/{one}", json={"name": "B.E. COMPUTER"}).status_code == 200  # its own
    assert w["alice"].request("DELETE", f"/programmes/{two}").json() == {"deleted": True}
    assert [action for action, _ in rows("programme")] == ["programme.created", "programme.created", "programme.changed", "programme.changed", "programme.deleted"]


@pytest.mark.parametrize("bad", [{"name": ""}, {"department": "  "}, {"institution": "\u200b"}, {"name": "x" * 201}, {"name": "a\nb"},
                                 {"name": "a\x00"}, {"name": None}])
def test_a_programme_needs_three_visible_texts(w, bad):
    one = new_programme(w["alice"])
    assert w["alice"].post("/programmes", json={**COMPUTER, "name": "Other", **bad}).status_code == 422
    assert w["alice"].request("PATCH", f"/programmes/{one}", json=bad).status_code == 422
    assert len(w["alice"].get("/programmes").json()["programmes"]) == 1


def test_a_programme_and_the_settings_of_a_plan_are_their_owners_alone(w):
    hers, his = new_programme(w["alice"]), new_programme(w["ben"])  # the same programme, one each
    for who, status in (("ben", 404), ("gina", 404), ("admin", 403), ("sam", 403)):
        assert w[who].request("PATCH", f"/programmes/{hers}", json={"name": "X"}).status_code == status
        assert w[who].request("DELETE", f"/programmes/{hers}").status_code == status
        for part, body in (("term", term("Y")), ("programme", {"programme_id": None}), ("method", {"method": None})):
            assert change(w, part, body, who=who).status_code == status
    for programme in (his, str(uuid.uuid4()), "nonsense", ""):
        r = change(w, "programme", {"programme_id": programme})
        assert (r.status_code, r.json()["detail"]) == (404, "Programme not found")
    assert view(w)["programme_id"] is None and w["gina"].get("/programmes").json() == {"programmes": []}


def test_a_programme_with_plans_is_not_deleted_until_they_are_taken_out(w):
    one = new_programme(w["alice"])
    assert change(w, "programme", {"programme_id": one}).json()["programme_id"] == one
    r = w["alice"].request("DELETE", f"/programmes/{one}")
    assert r.status_code == 409 and r.json()["detail"].startswith("1 course plan belongs to this programme.")
    assert view(w)["programme_id"] == one
    assert change(w, "programme", {"programme_id": None}).json()["programme_id"] is None
    assert w["alice"].request("DELETE", f"/programmes/{one}").status_code == 200


# ---------- the method ----------
def test_the_method_starts_empty_is_one_of_two_and_can_be_cleared(w):
    assert view(w)["po_method"] is None
    for bad in ("average", "", 1):
        assert change(w, "method", {"method": bad}).status_code == 422
    assert change(w, "method", {}).status_code == 422
    for method in ("weighted_mean", "scaled_strength", None):
        assert change(w, "method", {"method": method}).json()["po_method"] == method


def test_the_settings_are_recorded_once_with_the_value_before_and_after(w):
    one, start = new_programme(w["alice"]), len(plan_audit())
    for _ in range(2):
        change(w, "term", term("Y1"))
        change(w, "programme", {"programme_id": one})
        change(w, "method", {"method": "weighted_mean"})
    assert plan_audit()[start:] == [
        ("course_plan.term_changed", {"from": term(), "to": term("Y1")}),
        ("course_plan.programme_changed", {"from": None, "to": "B.E. Computer"}),
        ("course_plan.po_method_changed", {"from": None, "to": "weighted_mean"})]
    w["alice"].request("DELETE", f"/course-plans/{w['plan']}")
    action, payload = plan_audit()[-1]
    assert action == "course_plan.deleted"
    assert (payload["academic_year"], payload["programme"], payload["po_method"]) == ("Y1", "B.E. Computer", "weighted_mean")


def test_one_term_is_taken_by_one_of_many_requests_at_once(w):
    subject = view(w)["subject"]["id"]
    with ThreadPoolExecutor(5) as pool:
        codes = list(pool.map(lambda _: w["alice"].post("/course-plans", json={"subject_id": subject, "academic_year": "Y1"}).status_code, range(5)))
    assert sorted(codes) == [201] + [409] * 4
