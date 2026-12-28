"""Regression tests for the attainment audit of December 2026. Expected numbers are worked out by hand. Made-up people and marks.
On SQLite, and on PostgreSQL when configured."""
import csv
import io
import uuid

import pytest

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import programme_attainment, report_csv
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import mark, set_rule, sheet
from backend.tests.test_class_results import get
from backend.tests.test_course_plans_api import add_questions, map_question, w  # noqa: F401 (fixture)
from backend.tests.test_programmes_api import COMPUTER, change, new_programme, rows


def lines(content: bytes) -> list:
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))


def report(w, name="co-attainment") -> list:
    return lines(w["alice"].get(f"/course-plans/{w['plan']}/export/{name}").content)


@pytest.mark.parametrize("code", ["oex 1", "OEX1", " Oex  1 "])
def test_a_subject_code_in_another_spelling_is_the_same_course(w, code):
    def create(value):
        r = w["alice"].post("/assessments", json={"subject_code": value, "subject_name": "Networks", "title": "Quiz"})
        assert r.status_code == 201, r.text
        with new_session() as db:
            a = db.get(m.Assessment, uuid.UUID(r.json()["id"]))
            return a.subject_id, a.subject.code
    assert create(code) == create("OEX 1")
    assert create("OEX 11")[0] != create("OEX 1")[0]


def test_students_who_handed_nothing_in_are_named_and_change_no_figure(w):
    mark(w, "R1", 4, 2)
    before = get(w, f"/course-plans/{w['plan']}/attainment")
    with new_session() as db:
        a = db.query(m.Assessment).filter_by(title="Quiz A").one()
        here = db.query(m.Student).filter_by(roll_no="R1").one()
        absent = m.Student(roll_no="R2", name="B")
        db.add(absent)
        db.flush()
        db.add_all([m.AssessmentStudent(assessment_id=a.id, student_id=s.id) for s in (here, absent)])
        db.commit()
    assert get(w, f"/assessments/{w['A']}/distribution")["without_sheet"] == 1
    assert get(w, f"/course-plans/{w['plan']}/attainment") == before
    assert ["Missing", "Students on the roster of an assessment without an answer sheet in it, not counted: 1"] in report(w)


def test_a_question_out_of_nothing_is_reported_not_dropped(w):
    q = add_questions(w["A"], Q9=None)["Q9"]
    map_question(w["alice"], w["plan"], q, w["co"])
    set_rule(w, 50, 50, 60, 70)
    sheet(w["A"], "R1", {q: 0})
    co = get(w, f"/course-plans/{w['plan']}/attainment")["outcomes"][0]
    assert (co["status"], co["no_maximum"], co["undecided"]) == ("no_data", 1, 0)
    assert any("their questions have no maximum marks: 1" in line[1] for line in report(w) if line[:1] == ["Missing"])


@pytest.mark.parametrize("values, ok", [((1e-9, 1, 2, 3), False), ((50, 1e-9, 2, 3), False), ((0.01, 0.01, 2, 3), True)])
def test_a_target_so_small_that_no_marks_reach_it_is_refused(w, values, ok):
    body = dict(zip(("target_percent", "level1_percent", "level2_percent", "level3_percent"), values))
    r = change(w, "rule", body)
    assert r.status_code == (200 if ok else 422) and (ok or "0.01" in r.json()["detail"])


def test_the_report_shows_the_rule_as_it_was_entered(w):
    body = {"target_percent": 66.66667, "level1_percent": 33.333333, "level2_percent": 50, "level3_percent": 100}
    assert change(w, "rule", body).status_code == 200
    assert dict(r for r in report(w) if len(r) == 2)["Attainment rule"] == (
        "Target 66.66667% of a CO's marks; level 1 from 33.333333%, level 2 from 50%, level 3 from 100% of the students")


def test_marks_are_shown_without_the_noise_of_adding_them(w):
    q = add_questions(w["A"], Q7=1, Q8=1, Q9=1)
    sheet(w["A"], "R1", {q["Q7"]: 0.1, q["Q8"]: 0.2})
    student = get(w, f"/course-plans/{w['plan']}/students")["rows"][0]
    assert student["marks"] == round(student["marks"], 4)


@pytest.mark.parametrize("text, expected", [
    ("Asha;=1+1", "Asha;'=1+1"), ("a\n=1+1", "a\n'=1+1"), ("a\t @x", "a\t '@x"), ("a;;+1", "a;;'+1"),
    ("=1;=2", "'=1;'=2"), ("a, =b", "a, =b"), ("Rao; Ben", "Rao; Ben"), ("x-y", "x-y")])
def test_no_part_of_a_text_is_a_formula_with_another_separator(text, expected):
    assert report_csv._text(text) == expected


# ---------- a programme over several courses ----------
def programme_of_two(w, first="PO91", second="PO 91") -> str:
    """Two plans of Alice in one programme, each with one CO at level 3 or 0 and one PO."""
    programme = new_programme(w["alice"])
    set_rule(w, 50, 50, 60, 70)
    mark(w, "R1", 4, 2)
    map_question(w["alice"], w["plan"], w["qa"]["Q1a"], w["co"])
    other = w["alice"].post("/course-plans", json={"subject_id": get(w, f"/course-plans/{w['plan']}")["subject"]["id"], "academic_year": "2027"})
    assert other.status_code == 201, other.text
    for plan, code in ((w["plan"], first), (other.json()["id"], second)):
        assert change({**w, "plan": plan}, "programme", {"programme_id": programme}).status_code == 200
        assert w["alice"].post(f"/course-plans/{plan}/programme-outcomes", json={"kind": "PO", "code": code, "description": "d"}).status_code == 201
    return programme


def codes(w, programme) -> list:
    return [(o["code"], len(o["courses"])) for o in get(w, f"/programmes/{programme}/attainment")["outcomes"] if o["code"].upper().startswith("PO")]


def test_a_po_is_one_outcome_however_its_number_is_separated(w):
    before = len(get(w, f"/course-plans/{w['plan']}")["programme_outcomes"])
    out = codes(w, programme_of_two(w, "PO91", "po-91"))
    assert ("PO91", 2) in out and len(out) <= before + 1


@pytest.mark.parametrize("a, b, same", [("PO1", "PO 1", True), ("PO1", "po_1", True), ("PO 1.1", "PO1.1", True), ("PO1.1", "PO11", False),
                                        ("PO1", "PSO1", False), ("PO1", "PO2", False)])
def test_which_codes_are_the_same(a, b, same):
    key = lambda code: programme_attainment._match({"kind": "PO", "code": code})  # noqa: E731
    assert (key(a) == key(b)) is same


def test_two_spellings_in_one_plan_stay_two_outcomes(w):
    programme = programme_of_two(w, "PO91", "PO91")
    assert w["alice"].post(f"/course-plans/{w['plan']}/programme-outcomes", json={"kind": "PO", "code": "PO 91", "description": "e"}).status_code == 201
    out = dict(codes(w, programme))
    assert (out["PO91"], out["PO 91"]) == (2, 1)


def test_the_programme_report_holds_the_figures_of_the_page_and_is_recorded(w):
    programme = programme_of_two(w)
    r = w["alice"].get(f"/programmes/{programme}/export")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="programme-attainment-B.E.-Computer.csv"' in r.headers["content-disposition"]
    table = lines(r.content)
    page = get(w, f"/programmes/{programme}/attainment")
    at = table.index(["Kind", "Code", "Status", "Mean attainment (0-3)", "Courses used", "Courses left out", "Descriptions differ between courses"])
    shown = [line[:2] + line[3:6] for line in table[at + 1: at + 1 + len(page["outcomes"])]]
    assert shown == [[o["kind"], o["code"], "" if o["mean"] is None else str(o["mean"]), str(o["used"]), str(o["left_out"])] for o in page["outcomes"]]
    assert ("programme.exported", {"courses": 2, "outcomes": len(page["outcomes"])}) in rows("programme")
    assert "R1" not in r.text


def test_the_programme_report_is_for_its_owner_and_follows_the_filter(w):
    programme = programme_of_two(w)
    assert w["ben"].get(f"/programmes/{programme}/export").status_code == 404
    assert [x for x in rows("programme") if x[0] == "programme.exported"] == []
    of_2027 = lines(w["alice"].get(f"/programmes/{programme}/export", params={"academic_year": "2027"}).content)
    assert ["Academic year", "2027"] in of_2027
    start = of_2027.index(["Course", "Term", "Published results", "Method", "Attainment rule"])
    assert len(of_2027[start + 1: of_2027.index([], start)]) == 1
    assert COMPUTER["name"] in of_2027[1][1]
