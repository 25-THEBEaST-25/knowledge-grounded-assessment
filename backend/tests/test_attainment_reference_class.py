"""A class worked out by hand, step by step in docs/obe-attainment.md section 8, against what the pages and the CSV files say.
No expected number here comes from the application. Made-up marks. On SQLite, and on PostgreSQL when configured."""
import pytest

from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import attainment, figures, set_rule, sheet
from backend.tests.test_class_results import export, get, summary
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, strength, w  # noqa: F401 (fixture)
from backend.tests.test_programme_attainment import of_plan, short
from backend.tests.test_programmes_api import change

#              Test 1: Q1/10 Q2/5 Q3/5   Test 2: Q1/20 Q2/10 Q3/10 Q4/5 Q5/5
MARKS = {"S1": ((9, 4, 4), (16, 8, 5, 5, 0)),
         "S2": ((6, 3, 2), (12, 7, 4, 3, 5)),
         "S3": ((5, 4, 3), (10, 6, 3, 4, 1)),
         "S4": ((7, 1, 1), (15, 2, 5.5, 2, 5)),
         "S5": ((4, 5, 5), (8, 9, 2, 3, 0)),
         "S6": ((8, 0, 3), (14, 6, 1, 4, 5)),
         "S7": ((3, 3, 0), (11, 5, 6, 5, 2)),
         "S8": ((10, 5, 2.5), (20, 6.5, 0, 5, 5)),
         "S9": ((5.5, 3.5, 4), None)}  # not there for test 2
COS = [("CO1", 9, 6, 66.6667, 2), ("CO2", 9, 5, 55.5556, 1), ("CO3", 9, 7, 77.7778, 3), ("CO4", 8, 1, 12.5, 0)]
STRENGTHS = {"PO1": {"CO1": 3, "CO2": 2, "CO3": 1}, "PO2": {"CO2": 3, "CO4": 2}, "PO3": {"CO5": 3}, "PO4": {"CO4": 1},
             "PSO1": {"CO1": 1, "CO3": 3, "CO5": 2}, "PSO2": {}}
#                       PO1             PO2           PO3   PO4 PSO1             PSO2
BY_METHOD = {"weighted_mean": [1.8333, 0.6, None, 0, 2.75, None],  # 11/6, 3/5, -, 0/1, 11/4, -
             "scaled_strength": [1.2222, 0.5, None, 0, 1.8333, None]}  # 11/9, 3/6, -, 0/3, 11/6, -


@pytest.fixture()
def reference(w):
    alice, plan = w["alice"], w["plan"]
    first, second = new_assessment(alice, "Test 1"), new_assessment(alice, "Test 2")
    q1, q2 = add_questions(first, Q1=10, Q2=5, Q3=5), add_questions(second, Q1=20, Q2=10, Q3=10, Q4=5, Q5=5)
    cos = {"CO1": w["co"], **{c: add_outcome(alice, plan, c) for c in ("CO2", "CO3", "CO4", "CO5")}}
    pos = {"PO1": w["po"], **{p: add_outcome(alice, plan, p, "PSO" if p.startswith("PSO") else "PO") for p in list(STRENGTHS)[1:]}}
    for q, co in ((q1["Q1"], "CO1"), (q1["Q2"], "CO2"), (q1["Q3"], "CO3"), (q2["Q1"], "CO2"), (q2["Q2"], "CO3"), (q2["Q3"], "CO4"), (q2["Q4"], "CO1")):
        assert map_question(alice, plan, q, cos[co]).status_code == 200  # Q5 of test 2 is mapped to nothing
    for po, by in STRENGTHS.items():
        for co, s in by.items():
            assert strength(alice, plan, cos[co], pos[po], s).status_code == 200
    set_rule(w, 60, 50, 60, 70)
    for roll, (one, two) in MARKS.items():
        sheet(first, roll, dict(zip(q1.values(), one)))
        if two:
            sheet(second, roll, dict(zip(q2.values(), two)))
    sheet(first, "S10", dict(zip(q1.values(), (10, 5, 5))), published=False)  # full marks, which must not count
    return {**w, "first": first}


def test_the_levels_of_the_cos(reference):
    got = attainment(reference)["outcomes"]
    assert [(o["code"], *figures(o)) for o in got[:4]] == [(code, "calculated", *rest) for code, *rest in COS]
    assert (got[4]["code"], *figures(got[4])) == ("CO5", "no_questions", None, None, None, None)


@pytest.mark.parametrize("method", BY_METHOD)
def test_the_pos_and_psos_by_both_methods(reference, method):
    assert change(reference, "method", {"method": method}).status_code == 200
    got = {o["code"]: short(o) for o in of_plan(reference)["outcomes"]}
    assert [got[p][1] for p in STRENGTHS] == BY_METHOD[method]
    assert (got["PO3"][0], got["PSO2"][0]) == ("no_data", "not_mapped") and got["PSO1"][3] == ["CO5"]


def test_the_csv_files_say_the_same(reference):
    change(reference, "method", {"method": "weighted_mean"})
    _, rows = export(reference, "co-attainment")
    table = rows[rows.index([]) + 1:]
    found = [dict(zip(table[0], r)) for r in table[1:] if r and r[0] == "Whole plan"]
    assert [(r["CO"], int(r["Students counted"]), int(r["Students at the target"]), round(float(r["Share %"]), 4), int(r["Level (0-3)"]))
            for r in found[:4]] == COS
    assert (found[4]["CO"], found[4]["Level (0-3)"]) == ("CO5", "")
    _, rows = export(reference, "po-attainment")
    values = {r[1]: r[4] for r in rows if r and r[0] in ("PO", "PSO")}
    assert [float(values[p]) if values[p] else None for p in STRENGTHS] == BY_METHOD["weighted_mean"]


def test_the_distribution_of_test_1(reference):
    """Totals of 20: 17 11 12 9 14 11 6 17.5 13. Mean 110.5 / 9 / 20 = 61.3889 %, median 12 = 60 %."""
    assert summary(get(reference, f"/assessments/{reference['first']}/distribution")) == (9, 1, 61.3889, 60, 30, 87.5)
