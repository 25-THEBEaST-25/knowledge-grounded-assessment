"""Every figure of the analytics pages and their CSV files against the rows in the database.

The expected figures come from plain SQL and exact fractions in Expected below, written from docs/obe-attainment.md. Nothing of the
services that calculate the pages is used. The class is random with fixed seeds, and holds what must not count: unpublished results,
a sheet that was replaced, another teacher's assessment of the same subject, and one of another term. Made-up people and marks only.
On SQLite, and on PostgreSQL when configured."""
import random
from collections import defaultdict
from fractions import Fraction
from statistics import median

import pytest
import sqlalchemy as sa

from backend.app.db.session import new_session
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import link, set_rule, sheet
from backend.tests.test_class_results import export, get
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, strength, w  # noqa: F401 (fixture)
from backend.tests.test_programmes_api import change, new_programme, set_term

RULE = {False: (55, 30, 50, 70), True: (40, 35, 60, 75)}


def exact(number) -> Fraction | None:
    return None if number is None else Fraction(repr(float(number)))


def close(got, expected) -> bool:
    """What is shown is rounded to four places."""
    return got is None if expected is None else got is not None and abs(Fraction(repr(float(got))) - expected) <= Fraction(51, 1_000_000)


def key(value) -> str:
    return str(value).replace("-", "")


class Expected:
    """The figures of one plan, from its rows."""

    def __init__(self, plan: str):
        with new_session() as db:
            self.sql = lambda text, **values: [tuple(row) for row in db.execute(sa.text(text), values)]
            self._read(key(plan))

    def _read(self, plan: str) -> None:
        every = [(key(row[0]), *row[1:]) for row in self.sql(
            "SELECT id, subject_id, owner_user_id, term_key, target_percent, level1_percent, level2_percent, level3_percent, po_method, "
            "co_target_level, po_target_level FROM course_plans")]
        _, subject, owner, term, *rule, self.method, self.co_target, self.po_target = next(row for row in every if row[0] == plan)
        self.target, *self.cuts = map(exact, rule)
        self.assessments = {key(i): title for i, title, s, t, member, role in self.sql(
            "SELECT a.id, a.title, a.subject_id, a.term_key, m.user_id, m.role FROM assessments a JOIN assessment_members m ON m.assessment_id = a.id")
            if (s, t, member, role) == (subject, term, owner, "owner")}
        self.maximum = {key(q): (key(a), exact(most)) for q, a, most in self.sql(
            "SELECT s.id, q.assessment_id, s.max_marks FROM subquestions s JOIN questions q ON q.id = s.question_id")}
        self.cos = {key(i): code for i, code, p in self.sql("SELECT id, code, plan_id FROM course_outcomes") if key(p) == plan}
        self.pos = {key(i): code for i, code, p in self.sql("SELECT id, code, plan_id FROM programme_outcomes") if key(p) == plan}
        self.of_co = defaultdict(set)
        for question, p, co in self.sql("SELECT subquestion_id, plan_id, course_outcome_id FROM question_outcomes"):
            if key(p) == plan and self.maximum[key(question)][0] in self.assessments:
                self.of_co[self.cos[key(co)]].add(key(question))
        self.strengths = {(self.cos[key(co)], self.pos[key(po)]): s for co, po, s in self.sql(
            "SELECT course_outcome_id, programme_outcome_id, strength FROM outcome_mappings") if key(co) in self.cos}
        self.weights = {key(a): exact(x) for p, a, x in self.sql("SELECT plan_id, assessment_id, weight FROM assessment_weights")
                        if key(p) == plan and key(a) in self.assessments}
        self._read_results()

    def _read_results(self) -> None:
        newest, self.sheets = {}, []
        for i, a, student, _ in sorted(self.sql("SELECT id, assessment_id, student_id, created_at FROM submissions"), key=lambda row: str(row[3])):
            if key(a) in self.assessments:
                newest[key(a), key(student)] = key(i)  # a later sheet of the same student takes the place of an earlier one
        published = {key(i): (exact(total), exact(most)) for i, total, most, shown in self.sql(
            "SELECT submission_id, final_total, max_total, published FROM assessment_results") if shown}
        marks = {}
        for response, given, _ in sorted(self.sql("SELECT response_id, final_marks, created_at FROM human_reviews"), key=lambda row: str(row[2])):
            marks[key(response)] = exact(given)
        answers = defaultdict(list)
        for i, submission, question in self.sql("SELECT id, submission_id, subquestion_id FROM student_responses"):
            answers[key(submission)].append((key(question), marks.get(key(i))))
        roll = {key(i): number for i, number in self.sql("SELECT id, roll_no FROM students")}
        self.waiting = {a: sum(s not in published for (of, _), s in newest.items() if of == a) for a in self.assessments}
        self.results = [(a, roll[student], *published[s], answers[s]) for (a, student), s in newest.items() if s in published]

    # ---------- what the documents say ----------
    def of_questions(self, questions: set, results: list):
        """(students, reached, share, level) of the questions of one CO, or None if nobody has a percentage."""
        got = defaultdict(list)
        for _, student, _, _, answers in results:
            got[student] += [(m, self.maximum[q][1]) for q, m in answers if q in questions]
        shares = [100 * sum(m for m, _ in of) / sum(x for _, x in of) for of in got.values() if of and all(m is not None for m, _ in of)]
        if not shares:
            return None
        reached = sum(s >= self.target for s in shares)
        share = Fraction(100 * reached, len(shares))
        return len(shares), reached, share, sum(share >= cut for cut in self.cuts)

    def in_assessment(self, code: str, assessment: str):
        mine = {q for q in self.of_co[code] if self.maximum[q][0] == assessment}
        return self.of_questions(mine, [r for r in self.results if r[0] == assessment]) if mine else None

    def co_level(self, code: str):
        if not self.weights:
            found = self.of_questions(self.of_co[code], self.results) if self.of_co[code] else None
            return found and Fraction(found[3])
        parts = [(self.in_assessment(code, a), weight) for a, weight in self.weights.items()]
        used = [(found[3], weight) for found, weight in parts if found]
        return sum(level * weight for level, weight in used) / sum(weight for _, weight in used) if used else None

    def po_value(self, code: str):
        used = [(self.co_level(co), s) for (co, po), s in self.strengths.items() if po == code and self.co_level(co) is not None]
        if not used or not self.method:
            return None
        total = sum(level * s for level, s in used)
        return total / sum(s for _, s in used) if self.method == "weighted_mean" else total / (3 * len(used))

    def percentages(self, assessment: str | None = None) -> list:
        return [100 * total / most for a, _, total, most, _ in self.results if assessment in (None, a)]

    def of_student(self, roll: str):
        mine = [r for r in self.results if r[1] == roll]
        return sum(r[2] for r in mine), sum(r[3] for r in mine), len(mine)


def fill(w, rng: random.Random, assessments: list, maxima: dict) -> None:
    """Up to 14 students; each may miss a test, and some results are not published."""
    for i in range(rng.randint(6, 14)):
        for hours, (assessment, questions) in enumerate(assessments):
            if rng.random() < 0.15:
                continue
            some = {q: rng.randint(0, int(maxima[q] * 4)) / 4 for q in questions}
            if rng.random() < 0.15:  # a first sheet that was published and then replaced: it never counts
                sheet(assessment, f"R{i}", {q: maxima[q] for q in questions}, at=hours - 10)
            sheet(assessment, f"R{i}", some, published=rng.random() < 0.85, at=hours + i)


@pytest.fixture(params=[(1, False, "weighted_mean"), (2, True, "scaled_strength"), (3, True, "weighted_mean"), (4, False, "scaled_strength")],
                ids=lambda p: f"class{p[0]}-{'weights' if p[1] else 'no weights'}-{p[2]}")
def course(w, request):
    seed, weighted, method = request.param
    rng, alice, plan = random.Random(seed), w["alice"], w["plan"]
    cos = {"CO1": w["co"], **{c: add_outcome(alice, plan, c) for c in ("CO2", "CO3", "CO4", "CO5")}}
    pos = {"PO1": w["po"], **{p: add_outcome(alice, plan, p, "PSO" if p == "PSO1" else "PO") for p in ("PO2", "PO3", "PSO1")}}
    maxima, assessments = {}, []
    for title in ("Test 1", "Test 2", "End"):
        a = new_assessment(alice, title)
        questions = add_questions(a, **{f"Q{n}": rng.choice((2, 2.5, 5, 10)) for n in range(1, 6)})
        with new_session() as db:
            maxima |= {q: float(db.scalar(sa.text("SELECT max_marks FROM subquestions WHERE full_id = :f AND question_id IN "
                                                  "(SELECT id FROM questions WHERE assessment_id = :a)"),
                                          {"f": f, "a": key(a) if db.bind.dialect.name == "sqlite" else a})) for f, q in questions.items()}
        assessments.append((a, list(questions.values())))
        for q in questions.values():
            if (co := rng.choice([*list(cos)[:4], None])) is not None:  # CO5 has no question
                assert map_question(alice, plan, q, cos[co]).status_code == 200
    for co in cos:
        for po in list(pos)[:3]:  # nothing is mapped to PSO1
            if rng.random() < 0.7:
                assert strength(alice, plan, cos[co], pos[po], rng.randint(1, 3)).status_code == 200
    set_rule(w, *RULE[weighted])
    assert change(w, "method", {"method": method}).status_code == 200
    assert change(w, "targets", {"co_target_level": 1.7, "po_target_level": 1.1}).status_code == 200
    fill(w, rng, assessments, maxima)
    # What must not be seen in any figure: Ben's class in the same subject, and Alice's test of another term.
    for i in range(5):
        sheet(w["B"], f"R{i}", {w["qb"]["Q1"]: 5})
    old = new_assessment(alice, "Old test")
    sheet(old, "R1", {add_questions(old, Q1=50)["Q1"]: 50})
    set_term(w, old, "2020-21")
    if weighted:
        given = {a: rng.randint(1, 60) / 2 for a, _ in [(w["A"], None), *assessments]}
        assert change(w, "weights", {"weights": given}).status_code == 200
    return w


def test_the_levels_of_every_co(course):
    want, got = Expected(course["plan"]), get(course, f"/course-plans/{course['plan']}/attainment")
    assert got["results"] == len(want.results) > 0
    assert len(got["outcomes"]) == 5
    for o in got["outcomes"]:
        level = want.co_level(o["code"])
        assert close(o["level"], level), o
        assert (o["gap"], o["met"]) == (None, None) if level is None else close(o["gap"], Fraction(17, 10) - level) and o["met"] is (level >= Fraction(17, 10))
        if not want.weights and level is not None:
            students, reached, share, _ = want.of_questions(want.of_co[o["code"]], want.results)
            assert (o["students"], o["reached"]) == (students, reached) and close(o["share_percent"], share)
    assert {key(a["id"]): a["title"] for a in got["assessments"]} == want.assessments
    for a in got["assessments"]:
        assert a["results"] == sum(r[0] == key(a["id"]) for r in want.results)
        for o in a["outcomes"]:
            found = want.in_assessment(o["code"], key(a["id"]))
            assert (o["students"], o["reached"], o["level"]) == ((found[0], found[1], found[3]) if found else (None, None, None))
            assert close(o["share_percent"], found and found[2])


def test_every_po_and_pso_and_what_is_called_weak(course):
    want, url = Expected(course["plan"]), f"/course-plans/{course['plan']}"
    rows = get(course, f"{url}/programme-attainment")["outcomes"]
    assert {o["code"] for o in rows} == set(want.pos.values())
    for o in rows:
        assert close(o["value"], want.po_value(o["code"])), o
    figures = {**{c: (want.co_level(c), Fraction(17, 10)) for c in want.cos.values()}, **{p: (want.po_value(p), Fraction(11, 10)) for p in want.pos.values()}}
    weak = {code: target - value for code, (value, target) in figures.items() if value is not None and value < target}
    got = get(course, f"{url}/weak-outcomes")
    assert {o["code"] for o in got["weak"]} == set(weak) and all(close(o["gap"], weak[o["code"]]) for o in got["weak"])
    assert [weak[o["code"]] for o in got["weak"]] == sorted(weak.values(), reverse=True)  # the largest gap first
    assert {o["code"] for o in got["without_figure"]} == {code for code, (value, _) in figures.items() if value is None}


def test_the_distribution_of_the_plan_and_of_each_assessment(course):
    want = Expected(course["plan"])
    for assessment, url in [(None, f"/course-plans/{course['plan']}"), *((a, f"/assessments/{a}") for a in want.assessments)]:
        values, got = want.percentages(assessment), get(course, f"{url}/distribution")
        assert (got["results"], got["unpublished"]) == (len(values), want.waiting[assessment] if assessment else sum(want.waiting.values()))
        for name, expected in (("mean", sum(values) / len(values)), ("median", median(values)), ("min", min(values)), ("max", max(values))) if values else ():
            assert close(got[name], expected), name
        assert [b["count"] for b in got["bands"]] == [sum(min(int(v // 10), 9) == n for v in values) for n in range(10)]
        for q in got["questions"]:
            given = [100 * m / want.maximum[key(q["id"])][1] for r in want.results for question, m in r[4] if question == key(q["id"])]
            assert q["answers"] == len(given) and close(q["mean_percent"], sum(given) / len(given))


def test_every_student_and_their_own_page(course):
    want, got = Expected(course["plan"]), get(course, f"/course-plans/{course['plan']}/students", page_size=200)
    assert {s["roll_no"] for s in got["rows"]} == {r[1] for r in want.results}
    for s in got["rows"]:
        marks, most, results = want.of_student(s["roll_no"])
        assert (exact(s["marks"]), exact(s["max_marks"]), s["results"]) == (marks, most, results) and close(s["percent"], 100 * marks / most)
        for o in s["outcomes"]:
            mine = [(m, want.maximum[q][1]) for r in want.results if r[1] == s["roll_no"] for q, m in r[4] if q in want.of_co[o["code"]]]
            share = 100 * sum(m for m, _ in mine) / sum(x for _, x in mine) if mine else None
            assert close(o["percent"], share) and o["reached"] is (None if share is None else share >= want.target)
    who = got["rows"][0]["roll_no"]
    link(who, course["ids"]["sam"])
    own = [r for r in get(course, "/students/me/progress", who="sam")["results"] if key(r["assessment_id"]) in want.assessments]
    assert sorted((key(r["assessment_id"]), exact(r["final_total"]), exact(r["max_total"])) for r in own) == sorted(r[0:1] + r[2:4] for r in want.results if r[1] == who)
    assert all(close(r["percent"], 100 * exact(r["final_total"]) / exact(r["max_total"])) for r in own)


def test_the_comparison_the_overview_the_trend_and_the_programme(course):
    want, programme = Expected(course["plan"]), new_programme(course["alice"])
    assert change(course, "programme", {"programme_id": programme}).status_code == 200
    [row] = get(course, "/faculty/course-comparison")["rows"]
    values = want.percentages()
    assert row["results"] == len(values) and close(row["mean_percent"], sum(values) / len(values))
    assert all(close(o["level"], want.co_level(o["code"])) for o in row["outcomes"])
    over = get(course, "/faculty/overview")  # of all assessments of Alice's, that of another term too: 50 of 50
    assert over["results_published"] == len(values) + 1 and close(over["mean_percent"], (sum(values) + 100) / (len(values) + 1))
    assert over["sheets_waiting"] == over["waiting_to_publish"] == sum(want.waiting.values())
    trend = {o["code"]: o["values"][0]["value"] for o in get(course, f"/course-plans/{course['plan']}/trend")["outcomes"]}
    assert set(trend) == {*want.cos.values(), *want.pos.values()}
    assert all(close(value, want.co_level(code) if code.startswith("CO") else want.po_value(code)) for code, value in trend.items())
    assert all(close(o["mean"], want.po_value(o["code"])) for o in get(course, f"/programmes/{programme}/attainment")["outcomes"])


def test_the_csv_files(course):
    want = Expected(course["plan"])
    number = lambda cell: float(cell) if cell else None  # noqa: E731
    _, rows = export(course, "co-attainment")
    whole = {r[1]: number(r[4]) for r in rows if r and r[0] == "Whole plan"}
    assert set(whole) == set(want.cos.values()) and all(close(v, want.co_level(code)) for code, v in whole.items())
    _, rows = export(course, "po-attainment")
    values = {r[1]: number(r[4]) for r in rows if r and r[0] in ("PO", "PSO")}
    assert set(values) == set(want.pos.values()) and all(close(v, want.po_value(code)) for code, v in values.items())
    _, rows = export(course, "student-performance")
    table = rows[rows.index([]) + 1:]
    of_students = {r[0]: r for r in table[1:]}
    assert set(of_students) == {r[1] for r in want.results}
    for roll, r in of_students.items():
        marks, most, results = want.of_student(roll)
        assert (int(r[2]), exact(r[3]), exact(r[4])) == (results, marks, most) and close(number(r[5]), 100 * marks / most)
