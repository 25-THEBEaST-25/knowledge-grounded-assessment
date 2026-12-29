"""Assessment weights, target levels, weak outcomes and the printable report. Every expected number is worked out by hand here
or in docs/obe-attainment.md, and recomputed in this file with exact fractions; none comes from the application.

The class. Target mark 50 %, cut-offs 40 / 60 / 80 % of the students.

                 Internal              End
                 Q1 /10   Q2 /5        Q1 /20   Q2 /10
                 CO1      CO2          CO1      CO3
    S1           8        3            20       9
    S2           6        2.5          10       8
    S3           5        2            9        7
    S4           4        1            3        6
    S5           2        0            absent
    at the target 3 of 5  2 of 5       2 of 4   4 of 4
    share        60 %     40 %         50 %     100 %
    level        2        1            1        3

With weights Internal 30 and End 70:  CO1 = (2 x 30 + 1 x 70) / 100 = 1.3    CO2 = 1 x 30 / 30 = 1 (End has no question of it)
                                      CO3 = 3 x 70 / 70 = 3                  CO4 has no question, so no level
Without weights CO1 is of all marks together: 28/30, 16/30, 14/30, 7/30, 2/10, so 2 of 5 = 40 %, level 1.

    PO1  from CO1 (3), CO2 (2), CO3 (1), CO4 (1):  1.3 x 3 + 1 x 2 + 3 x 1 = 8.9;  8.9 / 6 = 1.4833  or  8.9 / 9 = 0.9889
    PO2  from CO4 (2):                             no figure
    PSO1 from CO1 (2):                             2.6 / 2 = 1.3  or  2.6 / 3 = 0.8667

Made-up people and marks only. On SQLite, and on PostgreSQL when configured."""
import random
import uuid
from fractions import Fraction
from types import SimpleNamespace as Row

import pytest
import sqlalchemy as sa

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.app.services import attainment as service, course_plans, programme_attainment
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import attainment, counting, figures, set_rule, sheet, whole_class
from backend.tests.test_class_results import export, get, head
from backend.tests.test_course_plans_api import (  # noqa: F401 (fixture)
    add_outcome, add_questions, alices, map_question, new_assessment, plan_audit, set_role, stored, strength, view, w,
)
from backend.tests.test_migrations import alembic, db_url, version  # noqa: F401 (fixture)
from backend.tests.test_programme_attainment import of_plan
from backend.tests.test_programmes_api import change, new_programme, set_term
from backend.tests.test_student_notices import _second_waits_for_first

INTERNAL = {"S1": (8, 3), "S2": (6, 2.5), "S3": (5, 2), "S4": (4, 1), "S5": (2, 0)}
END = {"S1": (20, 9), "S2": (10, 8), "S3": (9, 7), "S4": (3, 6)}
STRENGTHS = {"PO1": {"CO1": 3, "CO2": 2, "CO3": 1, "CO4": 1}, "PO2": {"CO4": 2}, "PSO1": {"CO1": 2}}


@pytest.fixture()
def course(w):
    """The class above in Alice's plan, without weights, targets or a method."""
    alice, plan = w["alice"], w["plan"]
    w["internal"], w["end"] = new_assessment(alice, "Internal"), new_assessment(alice, "End")
    w["q1"], w["q2"] = add_questions(w["internal"], Q1=10, Q2=5), add_questions(w["end"], Q1=20, Q2=10)
    w["cos"] = {"CO1": w["co"], **{c: add_outcome(alice, plan, c) for c in ("CO2", "CO3", "CO4")}}
    pos = {"PO1": w["po"], "PO2": add_outcome(alice, plan, "PO2", "PO"), "PSO1": add_outcome(alice, plan, "PSO1", "PSO")}
    for q, co in ((w["q1"]["Q1"], "CO1"), (w["q1"]["Q2"], "CO2"), (w["q2"]["Q1"], "CO1"), (w["q2"]["Q2"], "CO3")):
        assert map_question(alice, plan, q, w["cos"][co]).status_code == 200
    for po, by in STRENGTHS.items():
        for co, s in by.items():
            assert strength(alice, plan, w["cos"][co], pos[po], s).status_code == 200
    set_rule(w, 50, 40, 60, 80)
    w["sheets"] = {}
    for of, marks in (("internal", INTERNAL), ("end", END)):
        for roll, values in marks.items():
            w["sheets"][of, roll] = sheet(w[of], roll, dict(zip(w["q1" if of == "internal" else "q2"].values(), values)))
    return w


def weigh(w, who="alice", **weights):
    """By the key of the assessment in `w`."""
    return change(w, "weights", {"weights": {w[a]: weight for a, weight in weights.items()}}, who=who)


def aim(w, co=None, po=None, **kw):
    return change(w, "targets", {"co_target_level": co, "po_target_level": po}, **kw)


def levels(w) -> dict:
    return {o["code"]: (o["status"], o["level"]) for o in attainment(w)["outcomes"]}


def row(w, code: str) -> dict:
    return next(o for o in attainment(w)["outcomes"] if o["code"] == code)


def part(w, name: str, **params) -> dict:
    return get(w, f"/course-plans/{w['plan']}/{name}", **params)


def everything(w) -> list:
    return [attainment(w), of_plan(w), part(w, "distribution"), part(w, "students")]


# ---------- weights ----------
def test_without_weights_the_figures_are_as_they_always_were(course):
    assert levels(course) == {"CO1": ("calculated", 1), "CO2": ("calculated", 1), "CO3": ("calculated", 3), "CO4": ("no_questions", None)}
    assert figures(row(course, "CO1")) == ("calculated", 5, 2, 40, 1) and row(course, "CO1")["weighted"] is None
    assert attainment(course)["weighting"] == {"status": "none", "without": []}


def test_the_level_is_the_weighted_mean_of_the_levels_in_each_assessment(course):
    before = everything(course)
    assert weigh(course, internal=30, end=70).status_code == 200
    out = attainment(course)
    assert out["weighting"]["status"] == "complete"
    assert levels(course) == {"CO1": ("calculated", 1.3), "CO2": ("calculated", 1), "CO3": ("calculated", 3), "CO4": ("no_questions", None)}
    co1 = row(course, "CO1")
    assert (co1["students"], co1["reached"], co1["share_percent"]) == (None, None, None)  # no one share of the class gives 1.3
    assert (co1["weighted"]["total"], co1["weighted"]["divisor"], co1["weighted"]["left_out"]) == (130, 100, [])
    assert [(a["title"], a["weight"], a["level"], a["product"]) for a in co1["weighted"]["assessments"]] == [("Internal", 30, 2, 60), ("End", 70, 1, 70)]
    co2 = row(course, "CO2")["weighted"]
    assert (co2["total"], co2["divisor"], co2["left_out"]) == (30, 30, ["End"])
    assert [(a["status"], a["level"]) for a in co2["assessments"]] == [("calculated", 1), ("no_questions", None)]
    # In each assessment nothing changes, and without weights again everything is exactly as before.
    alone = [[(o["code"], *figures(o)) for o in a["outcomes"]] for a in out["assessments"] if a["weight"]]
    assert alone == [[("CO1", "calculated", 5, 3, 60, 2), ("CO2", "calculated", 5, 2, 40, 1)], [("CO1", "calculated", 4, 2, 50, 1), ("CO3", "calculated", 4, 4, 100, 3)]]
    assert course["alice"].request("DELETE", f"/course-plans/{course['plan']}/weights").status_code == 200
    assert everything(course) == before


@pytest.mark.parametrize("weights, co1", [((30, 70), 1.3), ((3, 7), 1.3), ((50, 50), 1.5), ((100, 0.01), 1.9999), ((1, 2), 1.3333)])
def test_weights_count_in_proportion(course, weights, co1):
    """(2a + b) / (a + b), e.g. 200.01 / 100.01 = 1.99990 and 4 / 3."""
    weigh(course, internal=weights[0], end=weights[1])
    assert row(course, "CO1")["level"] == co1


@pytest.mark.parametrize("method, po1, pso1, divisor", [("weighted_mean", 1.4833, 1.3, 6), ("scaled_strength", 0.9889, 0.8667, 9)])
def test_pos_are_calculated_from_the_exact_levels(course, method, po1, pso1, divisor):
    change(course, "method", {"method": method})
    weigh(course, internal=30, end=70)
    rows = {o["code"]: o for o in of_plan(course)["outcomes"]}
    assert (rows["PO1"]["value"], rows["PO1"]["total"], rows["PO1"]["divisor"], rows["PO1"]["left_out"]) == (po1, 8.9, divisor, ["CO4"])
    assert [(c["code"], c["level"], c["contribution"]) for c in rows["PO1"]["contributions"]] == [("CO1", 1.3, 3.9), ("CO2", 1, 2), ("CO3", 3, 3), ("CO4", None, None)]
    assert (rows["PO2"]["status"], rows["PO2"]["value"]) == ("no_data", None)
    assert rows["PSO1"]["value"] == pso1


def test_a_po_is_not_made_from_rounded_levels(course):
    """Weights 1 and 2: CO1 = 4/3. PO1 = (4 + 2 + 3) / 6 = 1.5 exactly, where 3 x 1.3333 would give 1.49998."""
    change(course, "method", {"method": "weighted_mean"})
    weigh(course, internal=1, end=2)
    aim(course, po=1.5)
    po1 = of_plan(course)["outcomes"][0]
    assert (po1["value"], po1["total"], po1["gap"], po1["met"]) == (1.5, 9, 0, True)


def test_one_weight_missing_and_no_co_has_a_level(course):
    change(course, "method", {"method": "weighted_mean"})
    weigh(course, internal=30)
    out = attainment(course)
    assert out["weighting"] == {"status": "incomplete", "without": [{"id": course["end"], "title": "End"}]}
    assert levels(course) == {**dict.fromkeys(("CO1", "CO2", "CO3"), ("weights_incomplete", None)), "CO4": ("no_questions", None)}
    assert [(o["status"], o["value"]) for o in of_plan(course)["outcomes"]] == [("weights_incomplete", None), ("no_data", None), ("weights_incomplete", None)]
    assert [o["level"] for a in out["assessments"] for o in a["outcomes"]] == [2, 1, 1, 3]  # each assessment still has its own
    aim(course, 1, 1)
    assert part(course, "weak-outcomes")["weak"] == []


def test_an_assessment_without_a_question_of_a_co_needs_no_weight(course):
    """Quiz A of the fixture has two questions, mapped to nothing."""
    weigh(course, internal=30, end=70)
    assert attainment(course)["weighting"]["status"] == "complete"
    map_question(course["alice"], course["plan"], course["qa"]["Q1a"], course["co"])
    assert attainment(course)["weighting"]["without"] == [{"id": course["A"], "title": "Quiz A"}]
    weigh(course, A=50)  # it has no published result: named and in neither sum
    assert row(course, "CO1")["level"] == 1.3 and row(course, "CO1")["weighted"]["left_out"] == ["Quiz A"]


def test_an_assessment_without_published_results_is_left_out_and_named(course):
    with new_session() as db:
        db.query(m.AssessmentResult).filter(m.AssessmentResult.submission_id.in_(
            [uuid.UUID(s) for (of, _), s in course["sheets"].items() if of == "end"])).update({"published": False})
        db.commit()
    weigh(course, internal=30, end=70)
    co1 = row(course, "CO1")
    assert (co1["level"], co1["weighted"]["left_out"], co1["weighted"]["divisor"]) == (2, ["End"], 30)
    assert co1["weighted"]["assessments"][1]["status"] == "no_data"
    assert (row(course, "CO3")["status"], row(course, "CO3")["level"], row(course, "CO3")["weighted"]["divisor"]) == ("no_data", None, None)  # no 0 / 0


def test_without_a_rule_weights_give_no_level(course):
    weigh(course, internal=30, end=70)
    course["alice"].request("DELETE", f"/course-plans/{course['plan']}/rule")
    assert set(levels(course).values()) == {("rule_not_set", None)}


def test_level_0_in_one_assessment_counts_as_0(course):
    """Cut-offs 70 / 80 / 90: CO1 is at 0 in both, CO3 at 3 and CO2 at 0. 0 is a level, not missing data."""
    set_rule(course, 50, 70, 80, 90)
    weigh(course, internal=30, end=70)
    assert levels(course) == {"CO1": ("calculated", 0), "CO2": ("calculated", 0), "CO3": ("calculated", 3), "CO4": ("no_questions", None)}


def test_a_student_without_decided_marks_is_left_out_of_that_assessment_only(course):
    """S6 has no marks for CO1 in Internal and 20 of 20 in End: there 3 of 5 = 60 %, level 2, so CO1 = (60 + 140) / 100 = 2."""
    sheet(course["internal"], "S6", {course["q1"]["Q1"]: None, course["q1"]["Q2"]: 0})
    sheet(course["end"], "S6", {course["q2"]["Q1"]: 20, course["q2"]["Q2"]: 0})
    weigh(course, internal=30, end=70)
    co1 = row(course, "CO1")
    assert (co1["level"], co1["undecided"]) == (2, None)
    assert [[o["undecided"] for o in a["outcomes"] if o["code"] == "CO1"] for a in attainment(course)["assessments"] if a["weight"]] == [[1], [0]]
    _, rows = export(course, "co-attainment")
    assert "Internal, CO1: students left out because nobody decided one of their marks: 1" in head(rows)["Missing"]


@pytest.mark.parametrize("leave, come_back", [
    (lambda w: set_term(w, w["end"], "Y9"), lambda w: set_term(w, w["end"])),
    (lambda w: set_role(w, w["end"], "alice@example.test", "grader"), lambda w: set_role(w, w["end"], "alice@example.test", "owner"))])
def test_an_assessment_that_leaves_the_plan_takes_its_weight_out_and_brings_it_back(course, leave, come_back):
    weigh(course, internal=30, end=70)
    leave(course)
    assert view(course)["weights"] == {course["internal"]: 30}
    assert (levels(course)["CO1"], levels(course)["CO3"]) == (("calculated", 2), ("no_questions", None))
    assert "End" not in str(attainment(course))
    r = weigh(course, end=10)
    assert (r.status_code, r.json()["detail"]) == (404, "Assessment not found")
    come_back(course)
    assert levels(course)["CO1"] == ("calculated", 1.3)
    leave(course)
    course["alice"].request("DELETE", f"/course-plans/{course['plan']}/weights")
    come_back(course)
    assert view(course)["weights"] == {} and levels(course)["CO1"] == ("calculated", 1)


def test_a_deleted_assessment_takes_its_weight_with_it(course):
    weigh(course, internal=30, end=70)
    with new_session() as db:
        db.execute(sa.delete(m.Assessment).where(m.Assessment.id == uuid.UUID(course["end"])))
        db.commit()
        assert db.query(m.AssessmentWeight.weight).all() == [(30,)]
    assert levels(course)["CO1"] == ("calculated", 2)


@pytest.mark.parametrize("weight", [0, -1, 0.001, 100.5, "30", True, float("inf")])
def test_a_weight_that_cannot_be_is_refused(course, weight):
    start = plan_audit()
    if weight == float("inf"):
        r = course["alice"].request("PATCH", f"/course-plans/{course['plan']}/weights", content='{"weights": {"%s": Infinity}}' % course["end"],
                                    headers={"Content-Type": "application/json"})
    else:
        r = weigh(course, internal=30, end=weight)
    assert r.status_code == 422, r.text
    assert view(course)["weights"] == {} and plan_audit() == start


def test_an_assessment_of_nobody_or_somebody_else_or_named_twice_gets_no_weight(course):
    for other in (course["B"], str(uuid.uuid4()), "nonsense"):
        r = change(course, "weights", {"weights": {course["internal"]: 30, other: 70}})
        assert (r.status_code, r.json()["detail"]) == (404, "Assessment not found")
    assert change(course, "weights", {"weights": {course["end"]: 30, course["end"].upper(): 70}}).status_code == 422
    assert view(course)["weights"] == {}


# ---------- targets ----------
def test_without_a_target_there_is_no_gap_and_no_judgement(course):
    change(course, "method", {"method": "weighted_mean"})
    for out in (attainment(course), of_plan(course)):
        assert out["target_level"] is None and all((o["gap"], o["met"]) == (None, None) for o in out["outcomes"])
    assert part(course, "weak-outcomes") == {"co_target_level": None, "po_target_level": None, "judged": 0, "without_figure": [], "weak": []}


def test_the_gap_is_the_target_minus_the_attainment_and_a_target_reached_exactly_is_met(course):
    """The class with weights 30 / 70: 1.3 of 1.3 is met, though 1.3 has no exact binary form."""
    change(course, "method", {"method": "weighted_mean"})
    weigh(course, internal=30, end=70)
    aim(course, 1.3, 1.5)
    assert {o["code"]: (o["gap"], o["met"]) for o in attainment(course)["outcomes"]} == {
        "CO1": (0, True), "CO2": (0.3, False), "CO3": (-1.7, True), "CO4": (None, None)}
    assert {o["code"]: (o["gap"], o["met"]) for o in of_plan(course)["outcomes"]} == {
        "PO1": (0.0167, False), "PO2": (None, None), "PSO1": (0.2, False)}  # 1.5 - 8.9 / 6 = 1 / 60


@pytest.mark.parametrize("target, met", [(1.3333, True), (1.3334, False), (1.33334, False)])
def test_the_target_is_compared_before_anything_is_rounded(course, target, met):
    """CO1 = 4/3, shown as 1.3333. A missed target never has a gap of 0."""
    weigh(course, internal=1, end=2)
    aim(course, target)
    co1 = row(course, "CO1")
    assert (co1["level"], co1["met"], co1["gap"] > 0) == (1.3333, met, not met)


def test_one_target_can_be_entered_without_the_other_and_cleared(course):
    aim(course, 3)
    assert (view(course)["co_target_level"], view(course)["po_target_level"]) == (3, None)
    assert aim(course).json()["co_target_level"] is None


@pytest.mark.parametrize("body", [{"co_target_level": 0, "po_target_level": None}, {"co_target_level": 3.01, "po_target_level": None},
                                  {"co_target_level": None, "po_target_level": -1}, {"co_target_level": 2}, {}, {"co_target_level": "2", "po_target_level": None},
                                  {"co_target_level": True, "po_target_level": None}])
def test_a_target_that_cannot_be_is_refused(course, body):
    start = plan_audit()
    assert change(course, "targets", body).status_code == 422
    assert plan_audit() == start and view(course)["co_target_level"] is None


# ---------- weak outcomes ----------
def test_weak_outcomes_are_those_below_the_target_largest_gap_first_with_what_the_data_shows(course):
    """Gaps: CO2 1.3 - 1 = 0.3, PSO1 1.5 - 1.3 = 0.2, PO1 1.5 - 1.4833 = 0.0167. Mean of Internal Q2: 8.5 of 25 = 34 %."""
    change(course, "method", {"method": "weighted_mean"})
    weigh(course, internal=30, end=70)
    aim(course, 1.3, 1.5)
    out = part(course, "weak-outcomes")
    assert [(o["kind"], o["code"], o["value"], o["target"], o["gap"]) for o in out["weak"]] == [
        ("CO", "CO2", 1, 1.3, 0.3), ("PSO", "PSO1", 1.3, 1.5, 0.2), ("PO", "PO1", 1.4833, 1.5, 0.0167)]
    assert (out["judged"], out["without_figure"]) == (5, [{"kind": "CO", "code": "CO4", "status": "no_questions"}, {"kind": "PO", "code": "PO2", "status": "no_data"}])
    co2, pso1, po1 = out["weak"]
    assert [(q["assessment"], q["question"], q["mean_percent"], q["answers"]) for q in co2["questions"]] == [("Internal", "Q2", 34, 5)]
    assert [(a["title"], a["level"], a["reached"], a["students"]) for a in co2["assessments"]] == [("Internal", 1, 2, 5)]
    assert [(c["code"], c["level"], c["strength"]) for c in po1["cos"]] == [("CO2", 1, 2), ("CO1", 1.3, 3), ("CO3", 3, 1)]
    assert pso1["highest_possible"] is None  # under the weighted mean every figure can be 3


def test_the_lowest_questions_come_first_and_only_those_of_the_co(course):
    """Of CO1: Internal Q1 25 of 50 = 50 %, End Q1 42 of 80 = 52.5 %; and three more in Quiz A, 0, 10 and 100 %."""
    qs = add_questions(course["A"], Q7=1, Q8=10, Q9=1)
    for q in qs.values():
        map_question(course["alice"], course["plan"], q, course["co"])
    sheet(course["A"], "S1", dict(zip(qs.values(), (1, 1, 0))))
    aim(course, 3)
    co1 = next(o for o in part(course, "weak-outcomes")["weak"] if o["code"] == "CO1")
    assert [(q["question"], q["mean_percent"]) for q in co1["questions"]] == [("Q9", 0), ("Q8", 10), ("Q1", 50)]


def test_scaled_strength_says_what_the_matrix_allows_at_most(course):
    """PO1: 3 x (3 + 2 + 1) / (3 x 3) = 2, and PSO1: 3 x 2 / 3 = 2. A target of 2.5 cannot be reached with this matrix."""
    change(course, "method", {"method": "scaled_strength"})
    aim(course, None, 2.5)
    out = part(course, "weak-outcomes")
    assert {o["code"]: o["highest_possible"] for o in out["weak"]} == {"PO1": 2, "PSO1": 2}
    assert not [o for o in out["weak"] + out["without_figure"] if o["kind"] == "CO"]  # COs have no target


# ---------- a second calculation ----------
def test_random_plans_against_a_second_calculation():
    """The formulas of docs/obe-attainment.md again, with nothing from the application."""
    rng, seen = random.Random(17), set()
    for _ in range(3000):
        parts = [(rng.choice([None, 0, 1, 2, 3]), Fraction(rng.randint(1, 10_000), 100)) for _ in range(rng.randint(1, 5))]
        given = [(Row(id=i, title=f"T{i}"), float(weight), None if level is None and rng.random() < 0.5 else {"level": level, "status": "x"})
                 for i, (level, weight) in enumerate(parts)]
        shown, exact = service._weighted({"target_percent": 50.0}, 1, True, given)
        used = [(level, weight) for level, weight in parts if level is not None]
        expected = sum(level * weight for level, weight in used) / sum(weight for _, weight in used) if used else None
        assert exact == expected and shown["weighted"]["left_out"] == [f"T{i}" for i, (level, _) in enumerate(parts) if level is None]
        assert shown["status"] == ("calculated" if used else "no_data") and (shown["level"] is None) == (not used)
        target = Fraction(rng.randint(1, 30_000), 10_000)
        verdict = service.against(float(target), exact)
        assert verdict["met"] == (None if expected is None else expected >= target)
        if expected is not None:
            assert abs(verdict["gap"] - float(target - expected)) < 0.0001 and 0 <= expected <= 3
            assert (verdict["gap"] > 0) is (expected < target)
        seen.add(verdict["met"])
        # The level goes into a PO as it is, beside another CO at level 2 with strength 1.
        s = rng.randint(1, 3)
        cos = [({"id": "a", "code": "CO1", "status": "", "level": shown["level"]}, s), ({"id": "b", "code": "CO2", "status": "", "level": 2}, 1)]
        for method, divisor in (("weighted_mean", s + 1), ("scaled_strength", 6)):
            po = programme_attainment._of_outcome(method, {}, cos, {"a": exact, "b": 2})[1]
            assert po == ((expected * s + 2) / divisor if used else Fraction(2, 1 if method == "weighted_mean" else 3))
    assert seen == {None, True, False}


def test_random_classes_through_the_database_against_a_second_calculation(w):
    """Marks, absences, unpublished sheets, unmapped questions and weights at random, stored and read back."""
    rng, alice, plan = random.Random(170), w["alice"], w["plan"]
    cos = [w["co"], add_outcome(alice, plan, "CO2"), add_outcome(alice, plan, "CO3")]
    set_rule(w, 50, 30, 50, 70)
    papers, marks = [], {}
    for n in range(3):
        aid = new_assessment(alice, f"Test {n}")
        maxima = {f"Q{i}": rng.choice([2, 4, 5, 10]) for i in range(1, 5)}
        ids = add_questions(aid, **maxima)
        of = {q: rng.choice([0, 1, 2, None]) for q in ids}
        for q, co in of.items():
            if co is not None:
                map_question(alice, plan, ids[q], cos[co])
        papers.append((aid, maxima, of))
        for s in range(8):
            if rng.random() < 0.8:
                got, published = {q: Fraction(rng.randint(0, 4 * x), 4) for q, x in maxima.items()}, rng.random() < 0.8
                sheet(aid, f"S{s}", {ids[q]: float(v) for q, v in got.items()}, published=published)
                if published:
                    marks[n, s] = got
    weights = [Fraction(rng.randint(1, 999), 10) for _ in papers]
    assert change(w, "weights", {"weights": {aid: float(x) for (aid, *_), x in zip(papers, weights)}}).status_code == 200
    found = 0
    for i, o in enumerate(attainment(w)["outcomes"]):
        total = divisor = Fraction(0)
        for n, (_, maxima, of) in enumerate(papers):
            questions = [q for q in of if of[q] == i]
            percents = [sum(got[q] for q in questions) * 100 / sum(maxima[q] for q in questions) for (k, _), got in marks.items() if k == n and questions]
            if percents:
                share = Fraction(100 * sum(p >= 50 for p in percents), len(percents))
                total, divisor = total + weights[n] * sum(share >= c for c in (30, 50, 70)), divisor + weights[n]
        found += bool(divisor)
        assert o["level"] == (round(float(total / divisor), 4) if divisor else None)
    assert found == 3


# ---------- who, and what is recorded ----------
def test_only_the_owner_reads_or_changes_any_of_it(course):
    weigh(course, internal=30, end=70)
    before, log = [stored(), view(course)], plan_audit()
    p = f"/course-plans/{course['plan']}"
    calls = [("GET", f"{p}/weak-outcomes", None), ("GET", f"{p}/trend", None), ("GET", f"{p}/report", None), ("GET", f"{p}/report?students=true", None),
             ("PATCH", f"{p}/weights", {"weights": {course["internal"]: 1}}), ("DELETE", f"{p}/weights", None),
             ("PATCH", f"{p}/targets", {"co_target_level": 1, "po_target_level": 1})]
    for method, url, body in calls:
        for who, status in (("ben", 404), ("gina", 404), ("admin", 403), ("sam", 403)):
            r = course[who].request(method, url, json=body)
            assert r.status_code == status, (who, method, url, r.text)
            assert status == 403 or r.json() == {"detail": "Course plan not found"}
    assert ([stored(), view(course)], plan_audit()) == (before, log)


def test_every_change_is_recorded_once_with_what_it_replaced(course):
    internal, end = course["internal"], course["end"]
    start = len(plan_audit())
    for _ in range(2):  # the second time nothing changes
        weigh(course, internal=30, end=70)
        aim(course, 2, 1.5)
    weigh(course, end=None)
    for _ in range(2):
        course["alice"].request("DELETE", f"/course-plans/{course['plan']}/weights")
    none = {"co_target_level": None, "po_target_level": None}
    assert plan_audit()[start:] == [
        ("course_plan.weights_changed", {"from": {}, "to": {internal: 30, end: 70}}),
        ("course_plan.targets_changed", {"from": none, "to": {"co_target_level": 2, "po_target_level": 1.5}}),
        ("course_plan.weights_changed", {"from": {internal: 30, end: 70}, "to": {internal: 30}}),
        ("course_plan.weights_changed", {"from": {internal: 30}, "to": {}})]
    weigh(course, internal=20)
    assert course["alice"].request("DELETE", f"/course-plans/{course['plan']}").status_code == 200
    action, payload = plan_audit()[-1]
    assert action == "course_plan.deleted" and (payload["weights"], payload["co_target_level"], payload["po_target_level"]) == ({internal: 20}, 2, 1.5)
    with new_session() as db:
        assert db.query(m.AssessmentWeight).count() == 0


def test_reading_records_and_changes_nothing_but_the_report_with_names(course):
    weigh(course, internal=30, end=70)
    before, log = stored(), plan_audit()
    for name in ("weak-outcomes", "trend", "report"):
        part(course, name)
    assert (stored(), plan_audit()) == (before, log)
    part(course, "report", students="true")
    assert plan_audit()[len(log):] == [("course_plan.exported", {"report": "printable", "results": 9, "students": 5})]


def test_two_changes_of_the_weights_at_once_run_one_after_the_other(course):
    r = _second_waits_for_first(lambda db: course_plans.set_weights(db, course["plan"], alices(course), {course["internal"]: 10.0}),
                                lambda: weigh(course, internal=30, end=70))
    assert r.status_code == 200 and view(course)["weights"] == {course["internal"]: 30, course["end"]: 70}
    assert [p["from"] for a, p in plan_audit() if a == "course_plan.weights_changed"] == [{}, {course["internal"]: 10}]


# ---------- the files and the printable report ----------
def section(rows: list, first: str) -> list:
    """The table whose heading starts with `first`, without the heading."""
    start = next(i for i, r in enumerate(rows) if r[:2] == first.split("|"))
    return rows[start + 1: rows.index([], start) if [] in rows[start:] else len(rows)]


def test_the_files_have_the_weights_the_targets_and_the_gaps(course):
    change(course, "method", {"method": "weighted_mean"})
    weigh(course, internal=30, end=70)
    aim(course, 1.3, 1.5)
    _, rows = export(course, "co-attainment")
    about = head(rows)
    assert about["Assessment weights"] == ["Internal: 30; End: 70"]
    assert (about["Target level of COs"], about["Target level of POs and PSOs"]) == (["1.3 of 3"], ["1.5 of 3"])
    assert "CO2: assessments left out of the weighted mean, without a level: End" in about["Missing"]
    assert section(rows, "Scope|CO")[0] == ["Whole plan", "CO1", "About CO1", "Calculated", "1.3", "", "", "", "2", ""]
    assert section(rows, "CO|Assessment")[:3] == [["CO1", "Internal", "Calculated", "2", "30.0", "60"], ["CO1", "End", "Calculated", "1", "70.0", "70"],
                                                  ["CO2", "Internal", "Calculated", "1", "30.0", "30"]]
    assert section(rows, "CO|Sum of level x weight")[:2] == [["CO1", "130", "100", "1.3", ""], ["CO2", "30", "30", "1", "End"]]
    assert section(rows, "Outcome|Attainment (0-3)") == [["CO1", "1.3", "1.3", "0", "Yes"], ["CO2", "1", "1.3", "0.3", "No"],
                                                         ["CO3", "3", "1.3", "-1.7", "Yes"], ["CO4", "", "1.3", "", "No figure"]]
    _, rows = export(course, "po-attainment")
    assert section(rows, "Kind|Code")[0] == ["PO", "PO1", "About PO1", "Calculated", "1.4833", "8.9", "6", "3", "CO4"]
    assert section(rows, "Outcome|Attainment (0-3)") == [["PO1", "1.4833", "1.5", "0.0167", "No"], ["PO2", "", "1.5", "", "No figure"], ["PSO1", "1.3", "1.5", "0.2", "No"]]


def test_the_files_say_what_was_not_entered_and_have_no_table_for_it(course):
    _, rows = export(course, "co-attainment")
    assert head(rows)["Assessment weights"] == ["None entered: the marks of all assessments count together"]
    assert head(rows)["Target level of COs"] == ["Not entered"] and rows.count([]) == 1
    weigh(course, internal=30)
    _, rows = export(course, "co-attainment")
    assert head(rows)["Assessment weights"] == ["Internal: 30 (incomplete)"]
    assert "No CO has a level until these assessments have a weight too: End" in head(rows)["Missing"]


def test_a_title_that_is_a_formula_is_not_run_in_the_new_tables(course):
    with new_session() as db:
        db.query(m.Assessment).filter_by(id=uuid.UUID(course["end"])).update({"title": "=1+1;=2"})
        db.commit()
    weigh(course, internal=30, end=70)
    r, rows = export(course, "co-attainment")
    assert ["CO1", "'=1+1;'=2", "Calculated", "1", "70.0", "70"] in rows
    assert not [cell for line in rows for cell in line if cell[:1] in tuple("=+@") or cell[:1] == "-" and not cell[1:2].isdigit()]
    assert b";=2" not in r.content


def test_the_programme_report_names_the_courses_with_weights(course):
    programme = new_programme(course["alice"])
    change(course, "programme", {"programme_id": programme})
    weigh(course, internal=30, end=70)
    r = course["alice"].get(f"/programmes/{programme}/export")
    assert r.status_code == 200 and '"Set, with assessment weights"' in r.text


def test_the_printable_report_holds_what_the_pages_show_and_names_students_only_when_asked(course):
    change(course, "method", {"method": "weighted_mean"})
    change(course, "programme", {"programme_id": new_programme(course["alice"])})
    weigh(course, internal=30, end=70)
    aim(course, 1.3, 1.5)
    out = part(course, "report")
    assert (out["subject"]["code"], out["programme"]["name"], out["academic_year"]) == ("CN", "B.E. Computer", None)
    assert out["made_at"].endswith("+00:00") and out["students"] is None and "Student S1" not in str(out)
    assert out["attainment"] == attainment(course) and out["programme_attainment"] == of_plan(course)
    assert out["weak_outcomes"] == part(course, "weak-outcomes") and out["distribution"] == part(course, "distribution")
    assert "CO4: No question is mapped to it" in out["missing"]
    named = part(course, "report", students="true")["students"]
    assert [s["name"] for s in named["students"]] == [f"Student S{i}" for i in range(1, 6)] and named["weighted"] is True


def test_a_plan_with_nothing_in_it_has_a_report(client, w):
    plan = w["alice"].post("/course-plans", json={"subject_id": view(w)["subject"]["id"], "academic_year": "Y1"}).json()["id"]
    out = get(w, f"/course-plans/{plan}/report", students="true")
    assert (out["attainment"]["outcomes"], out["programme_attainment"]["outcomes"], out["students"]["students"]) == ([], [], [])


def test_the_number_of_queries_does_not_grow_with_the_class(w, db_engine):
    set_rule(w, 50, 40, 60, 80)
    aim(w, 3, 3)
    counts = []
    for students in (1, 40):
        aid = new_assessment(w["alice"], f"Class of {students}")
        q = add_questions(aid, Q1=1)["Q1"]
        map_question(w["alice"], w["plan"], q, w["co"])
        whole_class(aid, [q], students, lambda i: 0.0)
        change(w, "weights", {"weights": {aid: 10}})
        line = []
        for name in ("attainment", "weak-outcomes", "trend", "report", "report?students=true"):
            with counting(db_engine) as statements:
                part(w, name)
            line.append(len(statements))
        counts.append(line)
    assert counts[0] == counts[1] and max(counts[1]) < 60, counts


# ---------- plans from before the upgrade ----------
def test_a_plan_from_before_the_upgrade_has_exactly_the_figures_it_had(db_url):
    """Stored at revision 0016 and read after the upgrade. Five students, target 50 %, cut-offs 40 / 60 / 80 %: CO1 5 of 5, level 3; CO2
    2 of 5 = 40 %, level 1. PO1 with strengths 3 and 2: 11 / 5 = 2.2. The two assessments get no weight."""
    alembic("upgrade", "head")
    engine = sa.create_engine(db_url)
    set_engine(engine)
    with new_session() as db:
        subject, ada = m.Subject(code="CN", name="Computer Networks"), m.User(name="Ada", email="ada@example.test", role="faculty")
        db.add_all([subject, ada])
        db.flush()
        plan = m.CoursePlan(subject_id=subject.id, owner_user_id=ada.id, target_percent=50, level1_percent=40, level2_percent=60, level3_percent=80,
                            po_method="weighted_mean")
        db.add(plan)
        db.flush()
        po = m.ProgrammeOutcome(plan_id=plan.id, kind="PO", code="PO1", description="d")
        db.add(po)
        papers = []
        for i, s in ((1, 3), (2, 2)):
            a, co = m.Assessment(subject_id=subject.id, title=f"T{i}"), m.CourseOutcome(plan_id=plan.id, code=f"CO{i}", description="d")
            db.add_all([a, co])
            db.flush()
            q = m.Question(assessment_id=a.id, qid="Q1")
            db.add_all([q, m.AssessmentMember(assessment_id=a.id, user_id=ada.id, role="owner")])
            db.flush()
            sq = m.SubQuestion(question_id=q.id, full_id="Q1", max_marks=1)
            db.add(sq)
            db.flush()
            db.add_all([m.QuestionOutcome(subquestion_id=sq.id, plan_id=plan.id, course_outcome_id=co.id),
                        m.OutcomeMapping(course_outcome_id=co.id, programme_outcome_id=po.id, strength=s)])
            papers.append((str(a.id), str(sq.id)))
        plan_id = plan.id
        db.commit()
    for i in range(5):
        sheet(papers[0][0], f"R{i}", {papers[0][1]: 1})
        sheet(papers[1][0], f"R{i}", {papers[1][1]: int(i < 2)})
    engine.dispose()
    alembic("downgrade", "0016")
    assert version(db_url) == "0016"
    alembic("upgrade", "0017")
    with new_session() as db:
        of_cos = service.of_plan(db, db.get(m.CoursePlan, plan_id))
        [po1] = programme_attainment.of_plan(db, db.get(m.CoursePlan, plan_id))["outcomes"]
    assert [figures(o) for o in of_cos["outcomes"]] == [("calculated", 5, 5, 100, 3), ("calculated", 5, 2, 40, 1)]
    assert (po1["value"], po1["total"], po1["divisor"], po1["met"]) == (2.2, 11, 5, None) and of_cos["weighting"]["status"] == "none"
    engine.dispose()
