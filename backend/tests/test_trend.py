"""One subject over several terms. Alice taught CN in five terms; in each, one assessment with one question of CO1 (1 mark), and
CO1 supports PO1 with strength 2. Rule everywhere: target mark 50 %, cut-offs 40 / 60 / 80 %. By hand:

    2024-25, Odd     3 of 4 = 75 %   level 2      first sheet at hour 0
    2025-26, Odd     1 of 2 = 50 %   level 1      hour 100
    2025-26, Even    2 of 2 = 100 %  level 3      hour 200: after "Odd", though not in the alphabet
    2025-26, Summer  no sheet        no data      after those with one
    no term          0 of 1 = 0 %    level 0      last: nothing says when

By the weighted mean PO1 has the level of CO1. Made-up people and marks only. On SQLite, and on PostgreSQL when configured."""
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import sheet
from backend.tests.test_class_results import get
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, strength, w  # noqa: F401 (fixture)
from backend.tests.test_programmes_api import set_term

RULE = {"target_percent": 50, "level1_percent": 40, "level2_percent": 60, "level3_percent": 80}
#         year       semester  marks           hour  CO1
TERMS = [("2025-26", "Summer", (), None, None), ("2025-26", "Even", (1, 1), 200, 3), ("2024-25", "Odd", (1, 1, 1, 0), 0, 2),
         ("2025-26", "Odd", (1, 0), 100, 1)]


@pytest.fixture()
def years(w):
    """The plan of `w` is the one without a term. `w["plans"]`: {(year, semester): plan}, `w["quiz"]`: its assessment."""
    alice, subject = w["alice"], get(w, f"/course-plans/{w['plan']}")["subject"]["id"]
    w["plans"], w["quiz"], w["co_of"], w["po_of"] = {}, {}, {}, {}
    for year, semester, marks, hour, _ in [*TERMS, (None, None, (0,), 300, 0)]:
        key = (year, semester)
        aid = w["quiz"][key] = new_assessment(alice, f"Exam {year} {semester}")
        q = add_questions(aid, Q1=1)["Q1"]
        if year:
            set_term(w, aid, year, semester)
            plan = alice.post("/course-plans", json={"subject_id": subject, "academic_year": year, "semester": semester}).json()["id"]
            co, po = add_outcome(alice, plan, "CO1"), add_outcome(alice, plan, "PO1", "PO")
        else:
            plan, co, po = w["plan"], w["co"], w["po"]
        w["plans"][key], w["co_of"][key], w["po_of"][key] = plan, co, po
        assert map_question(alice, plan, q, co).status_code == 200 and strength(alice, plan, co, po, 2).status_code == 200
        alice.request("PATCH", f"/course-plans/{plan}/rule", json=RULE)
        alice.request("PATCH", f"/course-plans/{plan}/method", json={"method": "weighted_mean"})
        for i, mark in enumerate(marks):
            sheet(aid, f"R{i}", {q: mark}, at=hour + i)
    return w


def trend(w) -> dict:
    return get(w, f"/course-plans/{w['plan']}/trend")


def of_term(w, key, part, body):
    r = w["alice"].request("PATCH", f"/course-plans/{w['plans'][key]}/{part}", json=body)
    assert r.status_code == 200, r.text


def test_the_terms_are_in_order_with_the_level_and_the_figure_of_each(years):
    out = trend(years)
    assert [(t["academic_year"], t["semester"], t["results"], t["current"]) for t in out["terms"]] == [
        ("2024-25", "Odd", 4, False), ("2025-26", "Odd", 2, False), ("2025-26", "Even", 2, False), ("2025-26", "Summer", 0, False), (None, None, 1, True)]
    assert out["terms"][0]["first_sheet_at"].startswith("2026-03-02T09:00") and out["terms"][3]["first_sheet_at"] is None
    assert [(o["kind"], o["code"], [v["value"] for v in o["values"]]) for o in out["outcomes"]] == [
        ("CO", "CO1", [2, 1, 3, None, 0]), ("PO", "PO1", [2, 1, 3, None, 0])]
    assert [v["status"] for v in out["outcomes"][0]["values"]] == ["calculated"] * 3 + ["no_data", "calculated"]
    assert out["differs"] == {"rule": False, "weights": False, "method": False}
    assert not any(o["descriptions_differ"] or o["mapping_differs"] for o in out["outcomes"])


def test_the_same_figures_from_whichever_plan_it_is_asked(years):
    first = trend(years)
    other = get(years, f"/course-plans/{years['plans']['2024-25', 'Odd']}/trend")
    assert other["outcomes"] == first["outcomes"] and [t["current"] for t in other["terms"]] == [True, False, False, False, False]


def test_numbers_in_a_year_count_by_value_and_not_as_text(years):
    of_term(years, ("2024-25", "Odd"), "term", {"academic_year": "Year 10", "semester": None})
    of_term(years, ("2025-26", "Odd"), "term", {"academic_year": "Year 9", "semester": None})
    assert [t["academic_year"] for t in trend(years)["terms"]] == ["2025-26", "2025-26", "Year 9", "Year 10", None]


@pytest.mark.parametrize("part, body, differs", [
    ("rule", {**RULE, "level3_percent": 90}, "rule"), ("method", {"method": "scaled_strength"}, "method")])
def test_figures_made_in_another_way_are_marked(years, part, body, differs):
    of_term(years, ("2025-26", "Summer"), part, body)
    assert not any(trend(years)["differs"].values())  # that term has no figure, so there is nothing to compare
    of_term(years, ("2024-25", "Odd"), part, body)
    assert trend(years)["differs"] == {**dict.fromkeys(("rule", "weights", "method"), False), differs: True}


def test_weights_are_shown_and_compared_in_proportion(years):
    for key in years["plans"]:
        of_term(years, key, "weights", {"weights": {years["quiz"][key]: 40}})
    out = trend(years)
    assert out["terms"][0]["weights"] == [{"assessment": "Exam 2024-25 Odd", "weight": 40}] and out["terms"][0]["weighting"] == "complete"
    assert out["differs"]["weights"] is True  # each exam has another title: which correspond is not known
    for aid in years["quiz"].values():
        rename(aid, "End exam")
    of_term(years, ("2024-25", "Odd"), "weights", {"weights": {years["quiz"]["2024-25", "Odd"]: 80}})
    assert trend(years)["differs"]["weights"] is False  # one assessment counts whole, whatever its weight
    years["alice"].request("DELETE", f"/course-plans/{years['plans']['2024-25', 'Odd']}/weights")
    assert trend(years)["differs"]["weights"] is True


def rename(assessment: str, title: str) -> None:
    with new_session() as db:
        db.query(m.Assessment).filter_by(id=uuid.UUID(assessment)).update({"title": title})
        db.commit()


def test_outcomes_are_matched_by_code_and_other_words_or_mappings_are_marked(years):
    alice, key = years["alice"], ("2024-25", "Odd")
    plan = years["plans"][key]
    alice.request("PATCH", f"/course-plans/{plan}/outcomes/{years['co_of'][key]}", json={"code": "co-1", "description": "Something else"})
    add_outcome(alice, plan, "CO2")
    assert trend(years)["outcomes"][2]["mapping_differs"] is False
    strength(alice, plan, years["co_of"][key], years["po_of"][key], 3)
    co1, co2, po1 = trend(years)["outcomes"]
    assert (co1["code"], [v["value"] for v in co1["values"]], co1["descriptions_differ"]) == ("CO1", [2, 1, 3, None, 0], True)
    assert [v["status"] for v in co2["values"]] == ["no_questions"] + ["not_in_plan"] * 4 and co2["descriptions_differ"] is False
    assert (po1["mapping_differs"], co1["mapping_differs"]) == (True, False)


def test_only_the_callers_own_plans_of_the_subject_are_in_it(years):
    subject = get(years, f"/course-plans/{years['plan']}")["subject"]["id"]
    bens = years["ben"].post("/course-plans", json={"subject_id": subject, "academic_year": "2025-26"}).json()["id"]
    new_assessment(years["alice"], "OS quiz", code="OS")
    os = next(s["id"] for s in years["alice"].get("/course-plans").json()["subjects_without_plan"] if s["code"] == "OS")
    years["alice"].post("/course-plans", json={"subject_id": os})
    assert len(trend(years)["terms"]) == 5
    out = years["ben"].get(f"/course-plans/{bens}/trend").json()
    assert [t["plan_id"] for t in out["terms"]] == [bens] and out["outcomes"] == []
