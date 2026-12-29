"""The distribution of published results, the students of a plan, courses side by side, and the CSV reports. Expected numbers
are worked out by hand here. Made-up people and marks only. On SQLite, and on PostgreSQL when configured."""
import csv
import io
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import report_csv
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import counting, mark, set_rule, sheet, whole_class
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, new_plan, plan_audit, set_role, strength, w  # noqa: F401 (fixture)
from backend.tests.test_programmes_api import change, new_programme, set_term, term


def get(w, url: str, who="alice", **params) -> dict:
    r = w[who].get(url, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def bands(out: dict) -> dict:
    return {b["from"]: b["count"] for b in out["bands"] if b["count"]}


def summary(out: dict) -> tuple:
    return tuple(out[k] for k in ("results", "unpublished", "mean", "median", "min", "max"))


# ---------- distribution ----------
def test_the_distribution_of_one_assessment(w):
    """Q1a of 4 and Q1b of 2, so percentages of 6 marks: 100, 50, 50, 16.6667 and 0. Mean 216.6667 / 5 = 43.3333, median 50.
    Q1a: 100, 25, 75, 25, 0 -> 45. Q1b: 100, 100, 0, 0, 0 -> 40."""
    for roll, a, b in (("R1", 4, 2), ("R2", 1, 2), ("R3", 3, 0), ("R4", 1, 0), ("R5", 0, 0)):
        mark(w, roll, a, b)
    mark(w, "R6", 4, 2, published=False)
    mark(w, "R7", None, None, status="NEEDS_REVIEW")
    out = get(w, f"/assessments/{w['A']}/distribution")
    assert summary(out) == (5, 2, 43.3333, 50, 0, 100) and out["without_percent"] == 0
    assert bands(out) == {0: 1, 10: 1, 50: 2, 90: 1} and len(out["bands"]) == 10
    assert [(q["question"], q["answers"], q["mean_percent"]) for q in out["questions"]] == [("Q1a", 5, 45), ("Q1b", 5, 40)]
    assert get(w, f"/course-plans/{w['plan']}/distribution") == {k: v for k, v in out.items() if k not in ("id", "title")}
    assert "Student" not in repr(out) and "R1" not in repr(out)


@pytest.mark.parametrize("marks, band", [(0, 0), (9.99, 0), (10, 10), (89.99, 80), (90, 90), (100, 90)])
def test_a_band_includes_its_lower_end_and_the_last_one_100(w, marks, band):
    q = add_questions(w["A"], Q9=100)["Q9"]
    sheet(w["A"], "R1", {q: marks})
    assert bands(get(w, f"/assessments/{w['A']}/distribution")) == {band: 1}


def test_a_band_starts_exactly_whatever_the_steps_of_the_marks(w):
    q = add_questions(w["A"], Q9=0.3)["Q9"]
    sheet(w["A"], "R1", {q: 0.3 * 0.7})  # 70 %, a little less in floating point
    assert bands(get(w, f"/assessments/{w['A']}/distribution")) == {70: 1}


def test_without_published_results_there_is_no_figure(w):
    mark(w, "R1", 0, 0, published=False)
    out = get(w, f"/assessments/{w['A']}/distribution")
    assert summary(out) == (0, 1, None, None, None, None) and bands(out) == {} and out["questions"] == []


def test_a_result_without_a_percentage_and_an_answer_without_one_are_counted_apart(w):
    q = add_questions(w["B"], Q9=None)["Q9"]
    sheet(w["B"], "R1", {q: 0})  # out of 0
    sheet(w["B"], "R2", {w["qb"]["Q1"]: None})
    out = get(w, f"/assessments/{w['B']}/distribution", who="ben")
    assert (out["results"], out["without_percent"], out["mean"]) == (2, 1, 0)  # R2: published with a total of 0 of 5
    assert [(x["question"], x["answers"], x["without_percent"], x["mean_percent"]) for x in out["questions"]] == [("Q1", 0, 1, None), ("Q9", 0, 1, None)]


def test_only_the_current_sheet_is_in_the_distribution(w):
    mark(w, "R1", 4, 2, at=1)
    mark(w, "R1", 0, 0, at=2)
    assert summary(get(w, f"/assessments/{w['A']}/distribution")) == (1, 0, 0, 0, 0, 0)


def test_a_plans_distribution_counts_every_result_of_its_term(w):
    second, other = new_assessment(w["alice"], "Quiz A2"), new_assessment(w["alice"], "Quiz A3")
    q2, q3 = add_questions(second, Q1=4)["Q1"], add_questions(other, Q1=4)["Q1"]
    mark(w, "R1", 4, 2)
    sheet(second, "R1", {q2: 1})
    set_term(w, other, "Y9")
    sheet(other, "R1", {q3: 0})
    out = get(w, f"/course-plans/{w['plan']}/distribution")
    assert summary(out) == (2, 0, 62.5, 62.5, 25, 100)
    assert [(q["assessment"], q["question"]) for q in out["questions"]] == [("Quiz A", "Q1a"), ("Quiz A", "Q1b"), ("Quiz A2", "Q1")]


# ---------- the students of a plan ----------
@pytest.fixture()
def class_of_four(w):
    """CO1 is Q1a (of 4), CO2 is Q1b (of 2); target 50 %.  R1 4+2 = 100 %, R2 1+2 = 50 %, R10 2+0 = 33.3333 %, and R3 with a
    second quiz: 0+1 of 6 and 4 of 4 = 5 of 10."""
    w["co2"] = add_outcome(w["alice"], w["plan"], "CO2")
    map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"])
    map_question(w["alice"], w["plan"], w["qa"]["Q1b"], w["co2"])
    set_rule(w, 50, 40, 60, 80)
    for roll, a, b in (("R10", 2, 0), ("R2", 1, 2), ("R1", 4, 2), ("R3", 0, 1)):
        mark(w, roll, a, b)
    w["A2"] = new_assessment(w["alice"], "Quiz A2")
    sheet(w["A2"], "R3", {add_questions(w["A2"], Q1=4)["Q1"]: 4})
    mark(w, "R4", 4, 2, published=False)
    return w


def students(w, **params) -> dict:
    return get(w, f"/course-plans/{w['plan']}/students", **params)


def test_students_with_their_percentage_and_the_cos_they_reached(class_of_four):
    out = students(class_of_four)
    assert [(s["roll_no"], s["name"], s["results"], s["marks"], s["max_marks"], s["percent"]) for s in out["rows"]] == [
        ("R1", "Student R1", 1, 6, 6, 100), ("R2", "Student R2", 1, 3, 6, 50), ("R3", "Student R3", 2, 5, 10, 50), ("R10", "Student R10", 1, 2, 6, 33.3333)]
    assert [[(o["code"], o["percent"], o["reached"]) for o in s["outcomes"]] for s in out["rows"]] == [
        [("CO1", 100, True), ("CO2", 100, True)], [("CO1", 25, False), ("CO2", 100, True)],
        [("CO1", 0, False), ("CO2", 50, True)], [("CO1", 50, True), ("CO2", 0, False)]]
    assert (out["total"], out["unpublished"], out["rule_set"]) == (4, 1, True)
    # the same students as the CO figures count: 2 of 4 for CO1, 3 of 4 for CO2
    cos = get(class_of_four, f"/course-plans/{class_of_four['plan']}/attainment")["outcomes"]
    assert [(o["reached"], o["students"]) for o in cos] == [(2, 4), (3, 4)]


@pytest.mark.parametrize("sort, order, expected", [
    ("roll_no", "asc", "R1 R2 R3 R10"), ("roll_no", "desc", "R10 R3 R2 R1"), ("name", "asc", "R1 R10 R2 R3"),
    ("percent", "asc", "R10 R2 R3 R1"), ("percent", "desc", "R1 R2 R3 R10")])
def test_students_are_sorted_and_paged(class_of_four, sort, order, expected):
    pages = [students(class_of_four, sort=sort, order=order, page=n, page_size=3) for n in (1, 2, 3)]
    assert [len(p["rows"]) for p in pages] == [3, 1, 0] and {p["total"] for p in pages} == {4}
    assert " ".join(s["roll_no"] for p in pages for s in p["rows"]) == expected


def test_what_cannot_be_said_about_a_student_is_null(class_of_four):
    w = class_of_four
    mark(w, "R5", None, 2)
    w["alice"].request("PATCH", f"/course-plans/{w['plan']}/questions/{w['qa']['Q1b']}", json={"course_outcome_id": None})
    r5 = next(s for s in students(w)["rows"] if s["roll_no"] == "R5")
    assert [(o["percent"], o["reached"], o["undecided"]) for o in r5["outcomes"]] == [(None, None, True), (None, None, False)]
    w["alice"].request("DELETE", f"/course-plans/{w['plan']}/rule")
    out = students(w)
    assert out["rule_set"] is False and {o["reached"] for s in out["rows"] for o in s["outcomes"]} == {None}


@pytest.mark.parametrize("params", [{"sort": "marks"}, {"order": "up"}, {"page": 0}, {"page_size": 0}, {"page_size": 201}])
def test_a_page_that_cannot_be_is_refused(w, params):
    assert w["alice"].get(f"/course-plans/{w['plan']}/students", params=params).status_code == 422


# ---------- who ----------
def test_results_of_a_class_are_for_its_faculty_only(class_of_four):
    w, p = class_of_four, f"/course-plans/{class_of_four['plan']}"
    for url in (f"{p}/distribution", f"{p}/students", *(f"{p}/export/{r}" for r in report_csv.REPORTS)):
        for who, status in (("ben", 404), ("gina", 404), ("admin", 403), ("sam", 403)):
            assert w[who].get(url).status_code == status, (who, url)
    for who, status in (("gina", 200), ("ben", 404), ("admin", 403), ("sam", 403)):  # Gina grades this one
        assert w[who].get(f"/assessments/{w['A']}/distribution").status_code == status
    assert w["gina"].get(f"/assessments/{w['A2']}/distribution").status_code == 404
    for who in ("admin", "sam"):
        assert w[who].get("/faculty/course-comparison").status_code == 403
    assert not [a for a, _ in plan_audit() if a == "course_plan.exported"]


# ---------- courses side by side ----------
def test_courses_are_compared_with_their_results_and_levels(class_of_four):
    """CN: percentages 33.3333, 50, 100, 16.6667 and 100 -> 60. CO1 2 of 4 = 50 % level 1; CO2 3 of 4 = 75 % level 2."""
    w = class_of_four
    change(w, "programme", {"programme_id": new_programme(w["alice"])})
    os = new_assessment(w["alice"], "OS quiz", code="OS")
    set_term(w, os, "Y1")
    plan = new_plan(w["alice"], "OS")["id"]
    w["os"] = plan
    change(w, "term", term("Y1"), plan="os")
    new_plan(w["ben"])
    out = get(w, "/faculty/course-comparison")
    assert [(c["subject"]["code"], c["academic_year"], c["programme"], c["results"], c["assessments"], c["mean_percent"]) for c in out["rows"]] == [
        ("CN", None, "B.E. Computer", 5, 2, 60), ("OS", "Y1", None, 0, 1, None)]
    assert [(o["code"], o["status"], o["level"], o["students"]) for o in out["rows"][0]["outcomes"]] == [("CO1", "calculated", 1, 4), ("CO2", "calculated", 2, 4)]
    assert (out["total"], out["terms"]) == (2, [term("Y1")])
    assert [c["plan_id"] for c in get(w, "/faculty/course-comparison", academic_year="y1")["rows"]] == [plan]
    assert get(w, "/faculty/course-comparison", semester="S1")["total"] == 0
    second = get(w, "/faculty/course-comparison", page=2, page_size=1)
    assert ([c["plan_id"] for c in second["rows"]], second["total"]) == ([plan], 2)
    assert get(w, "/faculty/course-comparison", who="gina")["rows"] == []


# ---------- reports ----------
def export(w, report: str):
    r = w["alice"].get(f"/course-plans/{w['plan']}/export/{report}")
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"\xef\xbb\xbf") and r.headers["content-type"] == "text/csv; charset=utf-8"
    return r, list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"), newline="")))


def head(rows: list) -> dict:
    out = {}
    for key, *value in rows[:rows.index([])]:
        out.setdefault(key, []).append(value[0])
    return out


def test_the_co_report_says_what_it_is_from_and_what_is_missing(class_of_four):
    w = class_of_four
    set_term(w, new_assessment(w["alice"], "Quiz old"), "Y0")
    r, rows = export(w, "co-attainment")
    assert "filename=\"co-attainment-CN.csv\"" in r.headers["content-disposition"]
    about = head(rows)
    assert about["Course"] == ["CN Subject CN"] and about["Published results"] == ["5"] and about["PO/PSO method"] == ["Not chosen"]
    assert about["Attainment rule"] == ["Target 50% of a CO's marks; level 1 from 40%, level 2 from 60%, level 3 from 80% of the students"]
    assert about["Made at"][0].endswith("UTC") and len(about["Made at"][0]) == len("2026-01-01 10:00 UTC")
    assert about["Missing"] == ["Answer sheets without a published result, not counted: 1", "Quiz A2: questions mapped to no CO: Q1",
                                "Assessment of another term, not counted: Quiz old (Y0)"]
    table = rows[rows.index([]) + 1:]
    assert table[1] == ["Whole plan", "CO1", "About CO1", "Calculated", "1", "2", "4", "50.0", "1", "0"]
    assert [line[:2] for line in table[1:]] == [["Whole plan", "CO1"], ["Whole plan", "CO2"], ["Quiz A", "CO1"], ["Quiz A", "CO2"]]


def test_the_po_report_has_the_sum_to_redo_by_hand(class_of_four):
    """PO1 from CO1 (level 1, strength 3) and CO2 (level 2, strength 1): 5 / 4 = 1.25. CO3 has no question."""
    w = class_of_four
    co3 = add_outcome(w["alice"], w["plan"], "CO3")
    for co, s in ((w["co"], 3), (w["co2"], 1), (co3, 2)):
        strength(w["alice"], w["plan"], co, w["po"], s)
    _, rows = export(w, "po-attainment")
    table = rows[rows.index([]) + 1:]
    assert table[1] == ["PO", "PO1", "About PO1", "Method not chosen", "", "", "", "0", "CO3"]
    change(w, "method", {"method": "weighted_mean"})
    _, rows = export(w, "po-attainment")
    assert head(rows)["PO/PSO method"] == ["Weighted mean: sum of (CO level x strength) / sum of strengths"]
    assert "CO3: No question is mapped to it" in head(rows)["Missing"]
    table = rows[rows.index([]) + 1:]
    assert table[1] == ["PO", "PO1", "About PO1", "Calculated", "1.25", "5", "4", "2", "CO3"]
    assert table[4:] == [["PO1", "CO1", "Calculated", "1", "3", "3"], ["PO1", "CO2", "Calculated", "2", "1", "2"],
                         ["PO1", "CO3", "No question is mapped to it", "", "2", ""]]


def test_the_student_report_lists_everybody_and_is_recorded_without_names(class_of_four):
    start = len(plan_audit())
    _, rows = export(class_of_four, "student-performance")
    table = rows[rows.index([]) + 1:]
    assert table[0][6:] == ["CO1 %", "CO1 target", "CO2 %", "CO2 target"]
    assert table[2] == ["R2", "Student R2", "1", "3.0", "6.0", "50.0", "25.0", "Not reached", "100.0", "Reached"] and len(table) == 5
    assert plan_audit()[start:] == [("course_plan.exported", {"report": "student-performance", "results": 5, "students": 4})]


def test_a_text_that_is_a_formula_is_not_run_by_a_spreadsheet(w):
    formulas = ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", " =1", "＝1+1"]
    with new_session() as db:
        for i, f in enumerate(formulas):
            db.add(m.Student(roll_no=f"{f}#{i}", name=f"{f}\";=2"))
        db.commit()
    for i, f in enumerate(formulas):
        mark(w, f"{f}#{i}", 1, 1)
    r, rows = export(w, "student-performance")
    table = rows[rows.index([]) + 2:]
    assert len(table) == len(formulas) and all(cell.startswith("'") for line in table for cell in line[:2])
    assert {line[1] for line in table} == {f"'{f}\";'=2" for f in formulas}  # nothing else is changed
    assert "Student 1" == report_csv._text("Student 1") and report_csv._cell(-1.5) == -1.5  # numbers stay numbers
    # Quoting does not help where ";" separates: there only the first cell of a line starts with its quote.
    assert b'=2";' not in r.content and b';=2' not in r.content and b";'=2\"," in r.content


@pytest.mark.parametrize("name, header", [
    ("a-CN 1.csv", "attachment; filename=\"a-CN-1.csv\"; filename*=UTF-8''a-CN%201.csv"),
    ("a-\"\r\nX: y/../ü.csv", "attachment; filename=\"a--X-y-..-.csv\"; filename*=UTF-8''a-%22%0D%0AX%3A%20y-..-%C3%BC.csv")])
def test_the_file_name_cannot_leave_its_header(name, header):
    assert report_csv.content_disposition(name) == header


def test_an_unknown_report_is_not_found(w):
    assert w["alice"].get(f"/course-plans/{w['plan']}/export/everything").status_code == 404


# ---------- size ----------
def test_the_number_of_queries_does_not_grow_with_the_class(w, db_engine):
    set_rule(w, 50, 40, 60, 80)
    counts = []
    for students_ in (1, 40):
        aid = new_assessment(w["alice"], f"Class of {students_}")
        q = add_questions(aid, Q1=1)["Q1"]
        map_question(w["alice"], w["plan"], q, w["co"])
        whole_class(aid, [q], students_, lambda i: 1.0)
        row = []
        for part in ("programme-attainment", "distribution", "students", "export/student-performance"):
            with counting(db_engine) as statements:
                assert w["alice"].get(f"/course-plans/{w['plan']}/{part}").status_code == 200
            row.append(len(statements))
        counts.append(row)
    assert counts[0] == counts[1] and max(counts[1]) < 40, counts
