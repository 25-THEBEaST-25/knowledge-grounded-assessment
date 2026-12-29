"""PO and PSO attainment from CO levels, for one plan and for a programme. Every expected number is worked out by hand here.

The class: five students, three questions of 1 mark, one for each CO. Rule: target 50 %, cut-offs 40 / 60 / 80 %.

    CO1  5 of 5 students reach the target  100 %  level 3
    CO2  2 of 5                             40 %  level 1
    CO3  3 of 5                             60 %  level 2

Made-up people, marks and rules only. On SQLite, and on PostgreSQL when configured."""
import pytest

from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import set_rule, sheet
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, plan_audit, strength, w  # noqa: F401 (fixture)
from backend.tests.test_programmes_api import change, new_programme, set_term, term

MARKS = [(1, 1, 1), (1, 1, 1), (1, 0, 1), (1, 0, 0), (1, 0, 0)]


def of_plan(w, plan="plan", who="alice") -> dict:
    r = w[who].get(f"/course-plans/{w[plan]}/programme-attainment")
    assert r.status_code == 200, r.text
    return r.json()


def of_programme(w, programme: str, **params) -> dict:
    r = w["alice"].get(f"/programmes/{programme}/attainment", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def short(row: dict) -> tuple:
    return row["status"], row["value"], row["used"], row["left_out"]


@pytest.fixture()
def marked(w):
    """The class above in Alice's plan. PO1 is supported by CO1 (3), CO2 (1) and CO3 (2). No method yet."""
    alice, plan = w["alice"], w["plan"]
    w["cos"] = [w["co"], add_outcome(alice, plan, "CO2"), add_outcome(alice, plan, "CO3")]
    w["qs"] = list(add_questions(w["A"], Q11=1, Q12=1, Q13=1).values())
    for q, co, s in zip(w["qs"], w["cos"], (3, 1, 2)):
        assert map_question(alice, plan, q, co).status_code == 200
        assert strength(alice, plan, co, w["po"], s).status_code == 200
    set_rule(w, 50, 40, 60, 80)
    for i, marks in enumerate(MARKS):
        sheet(w["A"], f"R{i}", dict(zip(w["qs"], marks)))
    return w


# ---------- one plan ----------
def test_nothing_is_calculated_until_the_method_is_chosen(marked):
    out = of_plan(marked)
    assert (out["method"], out["rule_set"], out["results"]) == (None, True, 5)
    [po] = out["outcomes"]
    assert short(po) == ("method_not_chosen", None, 0, [])
    assert (po["total"], po["divisor"]) == (None, None) and {c["contribution"] for c in po["contributions"]} == {None}


@pytest.mark.parametrize("method, divisor, value", [
    ("weighted_mean", 6, 2.3333),  # (3x3 + 1x1 + 2x2) / (3 + 1 + 2) = 14 / 6
    ("scaled_strength", 9, 1.5556)])  # 14 / (3 x 3 COs) = 14 / 9
def test_each_method_gives_its_own_figure_and_everything_to_redo_it_by_hand(marked, method, divisor, value):
    """The worked example of docs/obe-attainment.md."""
    change(marked, "method", {"method": method})
    [po] = of_plan(marked)["outcomes"]
    assert short(po) == ("calculated", value, 3, [])
    assert (po["total"], po["divisor"]) == (14, divisor)
    assert [(c["code"], c["level"], c["strength"], c["contribution"]) for c in po["contributions"]] == [
        ("CO1", 3, 3, 9), ("CO2", 1, 1, 1), ("CO3", 2, 2, 4)]


@pytest.mark.parametrize("method, divisor, value", [("weighted_mean", 5, 2.6), ("scaled_strength", 6, 2.1667)])
def test_a_co_without_a_level_is_left_out_and_named_and_never_counts_as_0(marked, method, divisor, value):
    """Without CO2: 9 + 4 = 13, over 3 + 2 = 5 or 3 x 2 = 6. As a 0 it would give 13/6 and 13/9."""
    map_question(marked["alice"], marked["plan"], marked["qs"][1], None)
    change(marked, "method", {"method": method})
    [po] = of_plan(marked)["outcomes"]
    assert short(po) == ("calculated", value, 2, ["CO2"]) and (po["total"], po["divisor"]) == (13, divisor)
    left_out = po["contributions"][1]
    assert (left_out["status"], left_out["level"], left_out["contribution"]) == ("no_questions", None, None)


def test_a_co_at_level_0_counts_and_a_figure_of_0_is_not_missing_data(marked):
    """CO2 with a target of 100 % of two marks nobody has: level 0, strength 1. (9 + 0 + 4) / 6."""
    change(marked, "method", {"method": "weighted_mean"})
    po2 = add_outcome(marked["alice"], marked["plan"], "PO2", "PO")
    strength(marked["alice"], marked["plan"], marked["cos"][1], po2, 3)
    set_rule(marked, 50, 50, 60, 80)  # 40 % of the students is now below level 1
    first, second = of_plan(marked)["outcomes"]
    assert short(first) == ("calculated", 2.1667, 3, [])  # 13 / 6
    assert short(second) == ("calculated", 0, 1, []) and second["contributions"][0]["contribution"] == 0


def test_why_there_is_no_figure_is_said(marked):
    add_outcome(marked["alice"], marked["plan"], "PSO1", "PSO")
    change(marked, "method", {"method": "weighted_mean"})
    assert [(o["code"], *short(o)) for o in of_plan(marked)["outcomes"]] == [
        ("PO1", "calculated", 2.3333, 3, []), ("PSO1", "not_mapped", None, 0, [])]
    for q in marked["qs"]:
        map_question(marked["alice"], marked["plan"], q, None)
    assert short(of_plan(marked)["outcomes"][0]) == ("no_data", None, 0, ["CO1", "CO2", "CO3"])
    marked["alice"].request("DELETE", f"/course-plans/{marked['plan']}/rule")
    assert short(of_plan(marked)["outcomes"][0]) == ("rule_not_set", None, 0, ["CO1", "CO2", "CO3"])


def test_unpublished_marks_do_not_count_and_reading_changes_nothing(w):
    map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"])
    strength(w["alice"], w["plan"], w["co"], w["po"], 2)
    set_rule(w, 50, 40, 60, 80)
    change(w, "method", {"method": "weighted_mean"})
    sheet(w["A"], "R1", {w["qa"]["Q1a"]: 4}, published=False)
    log = plan_audit()
    assert short(of_plan(w)["outcomes"][0]) == ("no_data", None, 0, ["CO1"])
    assert plan_audit() == log


# ---------- a programme ----------
@pytest.fixture()
def programme(marked):
    """Alice's two courses of one programme, both by the weighted mean. CN in Y1: PO1 = 14/6 (above). OS in Y2: one CO,
    level 1 (1 of 2 students, 50 %), strength 2, so po1 = 2/2 = 1; its PSO1 has no CO."""
    x, alice = marked, marked["alice"]
    x["programme"] = new_programme(alice)
    x["os"] = new_assessment(alice, "OS quiz", code="OS")
    set_term(x, x["A"], "Y1", "S1")
    change(x, "term", term("Y1", "S1"))
    set_term(x, x["os"], "Y2", "S1")
    subject = next(s["id"] for s in alice.get("/course-plans").json()["subjects_without_plan"] if s["code"] == "OS")
    x["plan2"] = alice.post("/course-plans", json={"subject_id": subject, "academic_year": "Y2", "semester": "S1"}).json()["id"]
    co, po = add_outcome(alice, x["plan2"], "CO1"), add_outcome(alice, x["plan2"], "po1", "PO")
    add_outcome(alice, x["plan2"], "PSO1", "PSO")
    q = add_questions(x["os"], Q1=1)["Q1"]
    map_question(alice, x["plan2"], q, co)
    strength(alice, x["plan2"], co, po, 2)
    alice.request("PATCH", f"/course-plans/{x['plan2']}/rule", json={"target_percent": 50, "level1_percent": 40, "level2_percent": 60, "level3_percent": 80})
    sheet(x["os"], "R1", {q: 1})
    sheet(x["os"], "R2", {q: 0})
    for plan in ("plan", "plan2"):
        assert change(x, "programme", {"programme_id": x["programme"]}, plan=plan).status_code == 200
        change(x, "method", {"method": "weighted_mean"}, plan=plan)
    return x


def lines(out: dict) -> list:
    return [(o["code"], o["status"], o["mean"], o["used"], o["left_out"]) for o in out["outcomes"]]


def test_the_figure_of_a_programme_is_the_mean_over_the_courses_that_have_one(programme):
    out = of_programme(programme, programme["programme"])
    assert lines(out) == [("PO1", "calculated", 1.6667, 2, 0), ("PSO1", "no_data", None, 0, 1)]  # (14/6 + 1) / 2 = 10/6
    assert [(c["subject"]["code"], c["academic_year"], c["value"]) for c in out["outcomes"][0]["courses"]] == [("CN", "Y1", 2.3333), ("OS", "Y2", 1)]
    assert [(c["subject"]["code"], c["method"], c["results"]) for c in out["courses"]] == [("CN", "weighted_mean", 5), ("OS", "weighted_mean", 2)]
    assert out["terms"] == [term("Y2", "S1"), term("Y1", "S1")] and out["mixed_methods"] is False
    assert out["outcomes"][0]["descriptions_differ"] is False  # "About PO1" and "About po1"
    other = programme["alice"].get(f"/course-plans/{programme['plan2']}").json()["programme_outcomes"][0]["id"]
    programme["alice"].request("PATCH", f"/course-plans/{programme['plan2']}/programme-outcomes/{other}", json={"description": "Something else"})
    assert of_programme(programme, programme["programme"])["outcomes"][0]["descriptions_differ"] is True


def test_filters_choose_the_courses(programme):
    p = programme["programme"]
    assert lines(of_programme(programme, p, academic_year="y1")) == [("PO1", "calculated", 2.3333, 1, 0)]
    assert lines(of_programme(programme, p, academic_year="Y2", semester="s1"))[0] == ("po1", "calculated", 1, 1, 0)
    assert len(of_programme(programme, p, semester="S1")["courses"]) == 2
    none = of_programme(programme, p, semester="S9")
    assert (none["courses"], none["outcomes"], len(none["terms"])) == ([], [], 2)


def test_figures_by_two_methods_are_shown_and_not_averaged(programme):
    change(programme, "method", {"method": "scaled_strength"}, plan="plan2")
    out = of_programme(programme, programme["programme"])
    assert (out["mixed_methods"], out["methods"]) == (True, ["scaled_strength", "weighted_mean"])
    assert lines(out)[0] == ("PO1", "mixed_methods", None, 2, 0)
    assert [c["value"] for c in out["outcomes"][0]["courses"]] == [2.3333, 0.6667]  # 2 / (3 x 1)
    assert lines(of_programme(programme, programme["programme"], academic_year="Y1"))[0] == ("PO1", "calculated", 2.3333, 1, 0)


def test_a_course_without_a_figure_is_left_out_and_says_why(programme):
    change(programme, "method", {"method": None}, plan="plan2")
    [po, _] = of_programme(programme, programme["programme"])["outcomes"]
    assert (po["status"], po["mean"], po["used"], po["left_out"]) == ("calculated", 2.3333, 1, 1)
    assert [(c["status"], c["value"]) for c in po["courses"]] == [("calculated", 2.3333), ("method_not_chosen", None)]


def test_a_programme_never_shows_the_plans_of_another_faculty_member(programme):
    subject = next(s["id"] for s in programme["ben"].get("/course-plans").json()["subjects_without_plan"])
    programme["bens"] = programme["ben"].post("/course-plans", json={"subject_id": subject}).json()["id"]
    his = new_programme(programme["ben"])
    assert change(programme, "programme", {"programme_id": programme["programme"]}, who="ben", plan="bens").status_code == 404
    assert change(programme, "programme", {"programme_id": his}, who="ben", plan="bens").status_code == 200
    assert len(of_programme(programme, programme["programme"])["courses"]) == 2
    for who, status in (("ben", 404), ("gina", 404), ("admin", 403), ("sam", 403)):
        assert programme[who].get(f"/programmes/{programme['programme']}/attainment").status_code == status
        assert programme[who].get(f"/course-plans/{programme['plan']}/programme-attainment").status_code == status
    assert [c["plan_id"] for c in programme["ben"].get(f"/programmes/{his}/attainment").json()["courses"]] == [programme["bens"]]
