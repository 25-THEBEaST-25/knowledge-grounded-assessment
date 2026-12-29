"""CO attainment, the faculty overview and a student's progress: which marks count, and what is said when there are none.

Marks are read from published results of current answer sheets only. Classes are stored directly, as publishing leaves them
(sheet() below); test_the_real_way_from_review_to_attainment goes the whole way. Made-up people, marks and rules only. On
SQLite, and on PostgreSQL when configured."""
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.tests.account_helpers import client, db_engine, fast_hashing, make_user  # noqa: F401 (fixtures)
from backend.tests.test_assessment_access import Account, accept_all, world  # noqa: F401 (fixture)
from backend.tests.test_course_plans_api import add_outcome, add_questions, map_question, new_assessment, new_plan, plan_audit, set_role, w  # noqa: F401 (fixture)

START = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
NOTHING = {"students": None, "reached": None, "share_percent": None, "level": None, "undecided": None, "no_maximum": None}


def sheet(assessment: str, roll: str, marks: dict, *, published=True, status="FINAL", at=0, maxima=None, rubric=None) -> str:
    """One answer sheet of a student: {question id: final marks, or None if nobody decided}. `at`: hours after START.
    `maxima`: what the published total was out of, if not the questions' present maxima. `rubric`: {question id: rubric total}."""
    with new_session() as db:
        student = db.query(m.Student).filter_by(roll_key=m.roll_key(roll)).first()
        if student is None:
            student = m.Student(roll_no=roll, name=f"Student {roll}")
            db.add(student)
            db.flush()
        sub = m.Submission(assessment_id=uuid.UUID(assessment), student_id=student.id, filename="s.png", file_sha256=uuid.uuid4().hex,
                           storage_path="none", status=status, created_at=START + timedelta(hours=at))
        db.add(sub)
        db.flush()
        full = 0.0
        for question, final in marks.items():
            sq = db.get(m.SubQuestion, uuid.UUID(question))
            r = m.StudentResponse(submission_id=sub.id, subquestion_id=sq.id, text="An answer")
            db.add(r)
            db.flush()
            full += (maxima or {}).get(question, sq.max_marks or 0)
            if final is not None:
                review(db, r.id, final, sq.max_marks)
            if rubric and question in rubric:
                crit = m.Rubric(subquestion_id=sq.id)
                db.add(crit)
                db.flush()
                c = m.RubricCriterion(rubric_id=crit.id, code="C1", description="Made up", max_marks=rubric[question])
                db.add(c)
                db.flush()
                db.add(m.CriterionScore(response_id=r.id, criterion_id=c.id, awarded=0, max_marks=rubric[question]))
        if status == "FINAL":
            total = sum(v for v in marks.values() if v is not None)
            db.add(m.AssessmentResult(submission_id=sub.id, status="FINAL", published=published, final_total=total, max_total=full))
        db.commit()
        return str(sub.id)


def review(db, response_id, final, maximum, at=0) -> None:
    db.add(m.HumanReview(response_id=response_id, reviewer="Alice", action="MODIFY", final_marks=final, max_marks=maximum, comment="c",
                         created_at=START + timedelta(hours=at)))
    db.flush()


def link(roll: str, user_id) -> None:
    with new_session() as db:
        db.query(m.Student).filter_by(roll_key=m.roll_key(roll)).one().user_id = user_id
        db.commit()


def set_rule(w, target, one, two, three) -> None:
    r = w["alice"].request("PATCH", f"/course-plans/{w['plan']}/rule", json={
        "target_percent": target, "level1_percent": one, "level2_percent": two, "level3_percent": three})
    assert r.status_code == 200, r.text


def attainment(w, who="alice", plan="plan") -> dict:
    r = w[who].get(f"/course-plans/{w[plan]}/attainment")
    assert r.status_code == 200, r.text
    return r.json()


def figures(row: dict) -> tuple:
    return row["status"], row["students"], row["reached"], row["share_percent"], row["level"]


def co1(w, **kw) -> tuple:
    return figures(attainment(w, **kw)["outcomes"][0])


@pytest.fixture()
def mapped(w):
    """Alice's Quiz A: Q1a (4 marks) and Q1b (2) both assess CO1. No rule yet."""
    for q in w["qa"].values():
        assert map_question(w["alice"], w["plan"], q, w["co"]).status_code == 200
    return w


def mark(w, roll, q1a, q1b, **kw) -> str:
    return sheet(w["A"], roll, {w["qa"]["Q1a"]: q1a, w["qa"]["Q1b"]: q1b}, **kw)


# ---------- when there is nothing to say ----------
def test_without_a_rule_there_are_no_figures_whatever_was_published(mapped):
    mark(mapped, "R1", 4, 2)
    out = attainment(mapped)
    assert out["rule"] is None and out["results"] == 1
    assert out["outcomes"] == [{"id": mapped["co"], "code": "CO1", "description": "About CO1", "status": "rule_not_set", "questions": 2, **NOTHING,
                                "weighted": None, "gap": None, "met": None}]
    assert out["assessments"][0]["outcomes"] == [{"id": mapped["co"], "code": "CO1", "status": "rule_not_set", "questions": 2, **NOTHING}]


def test_no_question_and_no_published_result_are_said_and_never_look_like_level_0(mapped):
    set_rule(mapped, 60, 50, 60, 70)
    add_outcome(mapped["alice"], mapped["plan"], "CO2")
    mark(mapped, "R1", 0, 0, published=False)
    out = attainment(mapped)
    assert [(o["code"], *figures(o)) for o in out["outcomes"]] == [
        ("CO1", "no_data", None, None, None, None), ("CO2", "no_questions", None, None, None, None)]
    assert out["results"] == 0
    assert (out["assessments"][0]["sheets"], out["assessments"][0]["results"]) == (1, 0)
    assert [o["code"] for o in out["assessments"][0]["outcomes"]] == ["CO1"]
    mark(mapped, "R2", 0, 0)  # now there is an answer, and it is level 0
    assert co1(mapped) == ("calculated", 1, 0, 0, 0)


def test_a_plan_that_covers_nothing_or_has_no_outcomes(client):
    make_user(email="alice@example.test")
    alice = Account("alice@example.test")
    aid = new_assessment(alice, "Quiz")
    x = {"alice": alice, "plan": new_plan(alice)["id"]}
    assert attainment(x) == {"rule": None, "results": 0, "target_level": None, "weighting": {"status": "none", "without": []}, "outcomes": [], "assessments": [
        {"id": aid, "title": "Quiz", "weight": None, "sheets": 0, "results": 0, "outcomes": [], "unmapped_questions": []}]}


def test_unmapped_questions_are_listed_not_guessed(w):
    map_question(w["alice"], w["plan"], w["qa"]["Q1b"], w["co"])
    set_rule(w, 60, 50, 60, 70)
    mark(w, "R1", 0, 2)  # Q1a went badly, but belongs to no CO
    out = attainment(w)
    assert out["assessments"][0]["unmapped_questions"] == [{"id": w["qa"]["Q1a"], "question": "Q1a", "text": "Text of Q1a?"}]
    assert figures(out["outcomes"][0]) == ("calculated", 1, 1, 100, 3)


# ---------- the calculation ----------
def test_students_who_reach_the_target_give_the_share_and_the_share_the_level(mapped):
    set_rule(mapped, 50, 40, 60, 80)
    for roll, a, b in [("R1", 4, 2), ("R2", 1, 2), ("R3", 1, 1), ("R4", 0, 0), ("R5", 3, 0)]:  # 6, 3, 2, 0 and 3 of 6
        mark(mapped, roll, a, b)
    assert co1(mapped) == ("calculated", 5, 3, 60, 2)


@pytest.mark.parametrize("reached, level", [(3, 0), (4, 1), (5, 1), (6, 2), (7, 2), (8, 3), (10, 3)])
def test_a_share_exactly_at_a_cut_off_reaches_it(mapped, reached, level):
    set_rule(mapped, 50, 40, 60, 80)
    for i in range(10):
        mark(mapped, f"R{i}", *((4, 2) if i < reached else (0, 0)))
    assert co1(mapped) == ("calculated", 10, reached, reached * 10, level)


def test_several_assessments_count_together_for_the_plan_and_alone_for_each(mapped):
    second = new_assessment(mapped["alice"], "Quiz A2")
    q = add_questions(second, Q1=6)["Q1"]
    map_question(mapped["alice"], mapped["plan"], q, mapped["co"])
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", 4, 2)
    mark(mapped, "R2", 0, 1)
    sheet(second, "r1", {q: 1})  # 7 of 12 together, 1 of 6 alone
    sheet(second, "R2", {q: 5})  # 6 of 12 together
    sheet(second, "R3", {q: 0})
    out = attainment(mapped)
    assert figures(out["outcomes"][0]) == ("calculated", 3, 2, 66.6667, 2)
    assert [figures(a["outcomes"][0]) for a in out["assessments"]] == [("calculated", 2, 1, 50, 1), ("calculated", 3, 1, 33.3333, 0)]
    assert (out["results"], out["outcomes"][0]["questions"]) == (5, 3)


@pytest.mark.parametrize("maxima, marks, target, reached", [
    ([1, 1], [0.7, 0.1], 40, 1), ([0.4, 0.6], [0.1, 0.5], 60, 1),
    ([1], [0.1 + 0.2 + 0.3], 60, 1), ([1], [0.6], 60, 1), ([0.3], [0.1 + 0.2], 100, 1),
    ([0.1, 0.2], [0.1, 0.08], 60, 1), ([0.1] * 10, [0.1] * 6 + [0] * 4, 60, 1), ([0.1] * 10, [0.1] * 7 + [0] * 3, 70, 1),
    ([5 / 3] * 3, [1, 1, 1], 60, 1), ([1 / 3] * 5, [1 / 3] * 3 + [0, 0], 60, 1), ([10 / 3, 5 / 3], [5 / 3, 4 / 3], 60, 1),
    ([1.1, 2.2], [1.1, 0.88], 60, 1), ([8.7], [5.22], 60, 1),
    ([100], [59.99], 60, 0), ([1] * 3, [1, 1, 0], 66.67, 0), ([1] * 3, [1, 1, 0], 66.66, 1), ([5 / 3] * 3, [1, 1, 0.999], 60, 0)])
def test_the_target_is_reached_exactly_whatever_the_steps_of_the_marks(w, maxima, marks, target, reached):
    """Sums of thirds and tenths fall a little beside the true value in floating point; a real shortfall is no rounding."""
    questions = add_questions(w["A"], **{f"Q{i}": x for i, x in enumerate(maxima, 10)})
    for q in questions.values():
        map_question(w["alice"], w["plan"], q, w["co"])
    set_rule(w, target, 50, 60, 70)
    sheet(w["A"], "R1", dict(zip(questions.values(), marks)))
    assert co1(w)[1:3] == (1, reached)


@pytest.mark.parametrize("students, reached, cut_off, level", [
    (3, 2, 66.67, 0), (3, 2, 66.66, 1), (7, 4, 400 / 7, 1), (1000, 583, 58.3, 1), (30, 17, 56.7, 0), (3, 1, 100 / 3, 1)])
def test_the_share_is_compared_before_it_is_rounded(w, students, reached, cut_off, level):
    question = add_questions(w["A"], Q9=1)["Q9"]
    map_question(w["alice"], w["plan"], question, w["co"])
    set_rule(w, 50, cut_off, 90, 95)
    if students <= 30:
        for i in range(students):
            sheet(w["A"], f"R{i}", {question: float(i < reached)})
    else:
        whole_class(w["A"], [question], students, lambda i: float(i < reached))
    assert co1(w)[1:3] == (students, reached) and co1(w)[4] == level


# ---------- which results count ----------
def test_only_published_results_count_and_unpublishing_takes_effect_at_once(mapped):
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", 4, 2)
    sid = mark(mapped, "R2", 0, 0, published=False)
    mark(mapped, "R3", None, None, status="NEEDS_REVIEW")
    assert co1(mapped) == ("calculated", 1, 1, 100, 3)
    assert (attainment(mapped)["assessments"][0]["sheets"], attainment(mapped)["results"]) == (3, 1)
    for published, students in ((True, 2), (False, 1)):
        with new_session() as db:
            db.query(m.AssessmentResult).filter_by(submission_id=uuid.UUID(sid)).one().published = published
            db.commit()
        assert co1(mapped)[1] == students


@pytest.mark.parametrize("newer_published, expected", [(True, ("calculated", 1, 0, 0, 0)), (False, ("no_data", None, None, None, None))])
def test_only_the_current_sheet_of_a_student_counts(mapped, newer_published, expected):
    """Earlier versions let two sheets of one student be published. The student is one student, with the later sheet."""
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", 4, 2, at=1)
    mark(mapped, "R1", 0, 0, at=2, published=newer_published)
    assert co1(mapped) == expected
    assert attainment(mapped)["assessments"][0]["sheets"] == 1
    assert attainment(mapped)["results"] == int(newer_published)


def test_a_replaced_sheet_does_not_count(mapped):
    set_rule(mapped, 50, 40, 60, 80)
    old, new = mark(mapped, "R1", 0, 0, at=1), mark(mapped, "R1", 4, 2, at=2)
    with new_session() as db:
        sub = db.get(m.Submission, uuid.UUID(old))
        db.add(m.ReplacementPermission(assessment_id=sub.assessment_id, student_id=sub.student_id, submission_id=sub.id,
                                       new_submission_id=uuid.UUID(new), reason="Blurred", closes_at=START))
        db.commit()
    assert co1(mapped) == ("calculated", 1, 1, 100, 3)


@pytest.mark.parametrize("q1a, q1b", [(4, None), (0, None), (None, None)])
def test_a_student_with_an_undecided_answer_is_left_out_of_that_co_and_counted(mapped, q1a, q1b):
    """Very old results can lack a review. 4 of 4 without the other question would flatter the student, and 0 for it would be
    a mark nobody gave: neither figure exists, and the page says that somebody is missing."""
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", q1a, q1b)
    out = attainment(mapped)["outcomes"][0]
    assert (figures(out), out["undecided"]) == (("no_data", None, None, None, None), 1)
    mark(mapped, "R2", 0, 1)
    mark(mapped, "R3", 4, 2)
    out = attainment(mapped)
    for row in (out["outcomes"][0], out["assessments"][0]["outcomes"][0]):
        assert (figures(row), row["undecided"]) == (("calculated", 2, 1, 50, 1), 1)


def test_an_undecided_answer_leaves_the_student_in_the_other_cos_and_assessments(mapped):
    second = new_assessment(mapped["alice"], "Quiz A2")
    q = add_questions(second, Q1=6)["Q1"]
    map_question(mapped["alice"], mapped["plan"], q, mapped["co"])
    map_question(mapped["alice"], mapped["plan"], mapped["qa"]["Q1b"], add_outcome(mapped["alice"], mapped["plan"], "CO2"))
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", None, 2)
    sheet(second, "R1", {q: 6})
    out = attainment(mapped)
    assert [(figures(o), o["undecided"]) for o in out["outcomes"]] == [
        (("no_data", None, None, None, None), 1), (("calculated", 1, 1, 100, 3), 0)]  # over both assessments CO1 lacks an answer
    assert [(a["title"], o["code"], figures(o), o["undecided"]) for a in out["assessments"] for o in a["outcomes"]] == [
        ("Quiz A", "CO1", ("no_data", None, None, None, None), 1), ("Quiz A", "CO2", ("calculated", 1, 1, 100, 3), 0),
        ("Quiz A2", "CO1", ("calculated", 1, 1, 100, 3), 0)]


def test_the_latest_review_decides(mapped):
    set_rule(mapped, 100, 40, 60, 80)
    mark(mapped, "R1", 4, 2)
    assert co1(mapped) == ("calculated", 1, 1, 100, 3)
    with new_session() as db:
        r = db.query(m.StudentResponse).join(m.Submission).join(m.Student).filter(
            m.Student.roll_no == "R1", m.StudentResponse.subquestion_id == uuid.UUID(mapped["qa"]["Q1a"])).one()
        review(db, r.id, 1, 4, at=5)
        review(db, r.id, 3, 4, at=3)
        db.commit()
    assert co1(mapped)[1:3] == (1, 0)  # Q1a: 1 of 4, decided last


def test_a_result_published_with_an_older_maximum_counts_as_published(mapped):
    """Before a question's own maximum always counted, an answer could be published out of the smaller rubric total. The
    student saw 3 of 3 for Q1a, not 3 of 4."""
    q = mapped["qa"]["Q1a"]
    set_rule(mapped, 90, 40, 60, 80)
    mark(mapped, "R1", 3, 2, maxima={q: 3}, rubric={q: 3})
    assert co1(mapped) == ("calculated", 1, 1, 100, 3)
    link("R1", mapped["ids"]["sam"])
    shown = mapped["sam"].get("/students/me/results").json()[0]
    result = mapped["sam"].get("/students/me/progress").json()["results"][0]
    assert [(x["final_marks"], x["max_marks"]) for x in shown["questions"]] == [(3, 3), (2, 2)]
    assert [(x["final_marks"], x["max_marks"], x["percent"]) for x in result["questions"]] == [(3, 3, 100), (2, 2, 100)]


def test_a_question_without_a_maximum_gives_no_percentage(w):
    q = add_questions(w["A"], Q9=None)["Q9"]
    map_question(w["alice"], w["plan"], q, w["co"])
    set_rule(w, 50, 40, 60, 80)
    sheet(w["A"], "R1", {q: 0})
    assert co1(w)[0] == "no_data"


def give_rubric(question: str, *marks: float) -> None:
    with new_session() as db:
        rubric = m.Rubric(subquestion_id=uuid.UUID(question), approved=True)
        rubric.criteria = [m.RubricCriterion(code=f"C{i}", position=i, description="Made up", max_marks=x) for i, x in enumerate(marks, 1)]
        db.add(rubric)
        db.commit()


@pytest.mark.parametrize("published_out_of, percent, figures_", [
    (4, 75, ("calculated", 1, 1, 100, 3)), (0, None, ("no_data", None, None, None, None))], ids=["now", "by an earlier version"])
def test_a_question_that_states_no_maximum_counts_out_of_its_rubric_as_published(w, published_out_of, percent, figures_):
    """The AI has scored nothing here. Earlier versions published such an answer out of 0, and it stays what the student saw."""
    q = add_questions(w["A"], Q9=None)["Q9"]
    give_rubric(q, 3, 1)
    map_question(w["alice"], w["plan"], q, w["co"])
    set_rule(w, 50, 40, 60, 80)
    sheet(w["A"], "R1", {q: 3 if published_out_of else 0}, maxima={q: published_out_of})
    link("R1", w["ids"]["sam"])
    assert co1(w) == figures_
    shown = w["sam"].get("/students/me/progress").json()["results"][0]["questions"][0]
    assert (shown["max_marks"], shown["percent"]) == (published_out_of, percent)
    assert w["sam"].get("/students/me/results").json()[0]["questions"][0]["max_marks"] == published_out_of
    listed = w["alice"].get(f"/course-plans/{w['plan']}/questions").json()["assessments"][0]["questions"]
    assert next(x for x in listed if x["question"] == "Q9")["max_marks"] == 4


# ---------- whose assessments ----------
def test_losing_ownership_removes_the_assessment_from_the_figures_at_once(mapped):
    second = new_assessment(mapped["alice"], "Quiz A2")
    q = add_questions(second, Q1=6)["Q1"]
    map_question(mapped["alice"], mapped["plan"], q, mapped["co"])
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", 0, 0)
    sheet(second, "R2", {q: 6})
    assert co1(mapped) == ("calculated", 2, 1, 50, 1)
    set_role(mapped, mapped["A"], "alice@example.test", "grader")
    out = attainment(mapped)
    assert figures(out["outcomes"][0]) == ("calculated", 1, 1, 100, 3)
    assert [a["title"] for a in out["assessments"]] == ["Quiz A2"] and out["outcomes"][0]["questions"] == 1
    r = mapped["admin"].request("DELETE", f"/assessments/{second}/members/{mapped['ids']['alice']}")
    assert r.status_code == 200, r.text
    assert attainment(mapped)["assessments"] == [] and co1(mapped)[0] == "no_questions"


def test_one_question_in_two_plans_is_counted_by_each_with_its_own_rule(mapped):
    set_role(mapped, mapped["A"], "ben@example.test", "owner")
    mapped["bens"] = new_plan(mapped["ben"])["id"]
    co9 = add_outcome(mapped["ben"], mapped["bens"], "CO9")
    map_question(mapped["ben"], mapped["bens"], mapped["qa"]["Q1b"], co9)
    set_rule(mapped, 60, 40, 60, 80)
    r = mapped["ben"].request("PATCH", f"/course-plans/{mapped['bens']}/rule", json={
        "target_percent": 10, "level1_percent": 97, "level2_percent": 98, "level3_percent": 99})
    assert r.status_code == 200
    mark(mapped, "R1", 0, 2)  # 2 of 6 for Alice's CO1, 2 of 2 for Ben's CO9
    assert co1(mapped) == ("calculated", 1, 0, 0, 0)
    ben = attainment(mapped, who="ben", plan="bens")
    assert figures(ben["outcomes"][0]) == ("calculated", 1, 1, 100, 3)
    assert {a["title"]: [q["question"] for q in a["unmapped_questions"]] for a in ben["assessments"]} == {"Quiz A": ["Q1a"], "Quiz B": ["Q1"]}
    assert {a["title"] for a in attainment(mapped)["assessments"]} == {"Quiz A"}


def test_reading_the_figures_records_and_changes_nothing(mapped):
    set_rule(mapped, 50, 40, 60, 80)
    mark(mapped, "R1", 4, 2)
    before = plan_audit()
    attainment(mapped)
    assert plan_audit() == before
    assert "R1" not in repr(before) and "Student" not in repr(before)  # nor is there a student in any of it


# ---------- the faculty overview ----------
def test_the_overview_is_empty_without_assessments_and_never_shows_a_mean_of_0(w):
    assert w["gina"].get("/faculty/overview").json() == {
        "assessments": 1, "sheets_waiting": 0, "waiting_to_publish": 0, "results_published": 0, "mean_percent": None}
    w["admin"].request("DELETE", f"/assessments/{w['A']}/members/{w['ids']['gina']}")
    assert w["gina"].get("/faculty/overview").json() == {
        "assessments": 0, "sheets_waiting": 0, "waiting_to_publish": 0, "results_published": 0, "mean_percent": None}


def test_the_overview_counts_current_sheets_of_the_callers_assessments(w):
    for i, status in enumerate(["UPLOADED", "PROCESSING", "EXTRACTED", "EVALUATING", "EVALUATED", "NEEDS_REVIEW", "FAILED"]):
        mark(w, f"W{i}", None, None, status=status)
    mark(w, "F1", 1, 1, published=False)
    mark(w, "P1", 4, 2)
    mark(w, "P2", 1, 0.5)  # 25 %
    mark(w, "P3", 0, 0, at=1)  # published, then a newer sheet that waits
    mark(w, "P3", None, None, at=2, status="NEEDS_REVIEW")
    sheet(w["B"], "P1", {w["qb"]["Q1"]: 0})  # Ben's
    expected = {"assessments": 1, "sheets_waiting": 7, "waiting_to_publish": 1, "results_published": 2, "mean_percent": 62.5}
    assert w["alice"].get("/faculty/overview").json() == expected
    assert w["gina"].get("/faculty/overview").json() == expected  # a grader views the same assessment
    assert w["ben"].get("/faculty/overview").json() == {
        "assessments": 1, "sheets_waiting": 0, "waiting_to_publish": 0, "results_published": 1, "mean_percent": 0}


# ---------- a student's progress ----------
def test_a_student_sees_only_their_own_published_current_results_in_date_order(w):
    assert w["sam"].get("/students/me/progress").json() == {"results": []}  # no student record yet
    add_questions(w["A"], Q10=1, Q2=1)
    mark(w, "R1", 3, 2, at=5)
    link("R1", w["ids"]["sam"])
    mark(w, "R2", 4, 2, at=6)  # somebody else
    sheet(w["B"], "R1", {w["qb"]["Q1"]: 1}, at=2)
    hidden = new_assessment(w["alice"], "Hidden quiz")
    sheet(hidden, "R1", {add_questions(hidden, Q1=1)["Q1"]: 1}, published=False)
    twice = new_assessment(w["alice"], "Quiz with two sheets")
    q = add_questions(twice, Q1=4)["Q1"]
    sheet(twice, "R1", {q: 4}, at=7)
    sheet(twice, "R1", {q: 1}, at=8)
    r = w["sam"].get("/students/me/progress").json()
    assert [(x["assessment"], x["final_total"], x["max_total"], x["percent"]) for x in r["results"]] == [
        ("Quiz B", 1, 5, 20), ("Quiz A", 5, 6, 83.3333), ("Quiz with two sheets", 1, 4, 25)]
    assert r["results"][1] == {
        "assessment_id": w["A"], "assessment": "Quiz A", "subject": "Subject CN", "submitted_at": "2026-03-02T14:00:00+00:00",
        "final_total": 5, "max_total": 6, "percent": 83.3333, "questions": [
            {"question": "Q1a", "question_text": "Text of Q1a?", "final_marks": 3, "max_marks": 4, "percent": 75},
            {"question": "Q1b", "question_text": "Text of Q1b?", "final_marks": 2, "max_marks": 2, "percent": 100}]}
    assert "Hidden" not in repr(r) and "R2" not in repr(r)


def test_progress_is_for_students_and_the_rest_for_faculty(w):
    for who in ("alice", "admin"):
        assert w[who].get("/students/me/progress").status_code == 403
    for who in ("sam", "admin"):
        assert w[who].get("/faculty/overview").status_code == 403
        assert w[who].get("/course-plans").status_code == 403


# ---------- the size of the class ----------
def whole_class(assessment: str, questions: list, students: int, marks) -> None:
    """Many published sheets, stored in a few statements."""
    aid, now = uuid.UUID(assessment), START
    rows = {t: [] for t in (m.Student, m.Submission, m.StudentResponse, m.HumanReview, m.AssessmentResult)}
    for i in range(students):
        st, sub, roll = uuid.uuid4(), uuid.uuid4(), uuid.uuid4().hex
        rows[m.Student].append({"id": st, "roll_no": roll, "roll_key": roll, "name": roll})
        rows[m.Submission].append({"id": sub, "assessment_id": aid, "student_id": st, "filename": "s", "file_sha256": roll,
                                   "storage_path": "none", "status": "FINAL", "created_at": now})
        for q in questions:
            r = uuid.uuid4()
            rows[m.StudentResponse].append({"id": r, "submission_id": sub, "subquestion_id": uuid.UUID(q), "text": "a"})
            rows[m.HumanReview].append({"id": uuid.uuid4(), "response_id": r, "reviewer": "A", "action": "MODIFY",
                                        "final_marks": marks(i), "max_marks": 1.0, "comment": "c"})
        rows[m.AssessmentResult].append({"id": uuid.uuid4(), "submission_id": sub, "status": "FINAL", "published": True,
                                         "final_total": marks(i) * len(questions), "max_total": float(len(questions))})
    with new_session() as db:
        for table, values in rows.items():
            db.execute(sa.insert(table), values)
        db.commit()


@contextmanager
def counting(engine):
    statements = []

    def seen(_conn, _cursor, statement, *_):
        statements.append(statement)
    sa.event.listen(engine, "before_cursor_execute", seen)
    try:
        yield statements
    finally:
        sa.event.remove(engine, "before_cursor_execute", seen)


def test_the_number_of_queries_does_not_grow_with_the_class_or_the_paper(w, db_engine):
    set_rule(w, 50, 40, 60, 80)
    urls = [("alice", f"/course-plans/{w['plan']}{part}") for part in ("", "/questions", "/attainment")]
    urls += [("alice", "/course-plans"), ("alice", "/faculty/overview"), ("sam", "/students/me/progress")]
    counts = []
    for round_, students in enumerate((1, 40)):
        aid = new_assessment(w["alice"], f"Class of {students}")
        questions = list(add_questions(aid, **{f"Q{i}": 1 for i in range(1, 2 + 5 * round_)}).values())
        for q in questions:
            map_question(w["alice"], w["plan"], q, w["co"])
        with new_session() as db:  # a maximum read from the rubric takes no query of its own
            db.query(m.SubQuestion).filter(m.SubQuestion.id.in_([uuid.UUID(q) for q in questions])).update({"max_marks": None})
            db.commit()
        for q in questions:
            give_rubric(q, 0.5, 0.5)
        whole_class(aid, questions, students, lambda i: 1.0)
        sheet(aid, "SAM", dict.fromkeys(questions, 1), maxima=dict.fromkeys(questions, 1))
        if round_ == 0:
            link("SAM", w["ids"]["sam"])
        row = []
        for who, url in urls:
            with counting(db_engine) as statements:
                assert w[who].get(url).status_code == 200
            row.append(len(statements))
        counts.append(row)
    assert co1(w)[1] == 42
    assert counts[0] == counts[1] and max(counts[1]) < 20, counts


# ---------- the whole way ----------
def test_the_real_way_from_review_to_attainment(world):
    """Read, evaluated, reviewed, published and unpublished through the API: Sam gets full marks from the fakes."""
    w = {**world, "A": world["X"]["id"]}
    w["plan"] = new_plan(w["alice"])["id"]
    w["co"] = add_outcome(w["alice"], w["plan"], "CO1")
    listed = w["alice"].get(f"/course-plans/{w['plan']}/questions").json()["assessments"]
    assert [(a["title"], [q["question"] for q in a["questions"]]) for a in listed] == [("Quiz X", ["Q1a", "Q1b"])]
    for q in listed[0]["questions"]:
        map_question(w["alice"], w["plan"], q["id"], w["co"])
    set_rule(w, 60, 50, 60, 70)
    sid = world["X"]["submission"]
    assert co1(w)[0] == "no_data"  # evaluated by the AI, which counts for nothing
    accept_all(w["alice"], world["X"])
    assert co1(w)[0] == "no_data"  # decided, not published
    assert w["alice"].get("/faculty/overview").json()["waiting_to_publish"] == 1
    assert w["alice"].post(f"/submissions/{sid}/publish").status_code == 200
    assert co1(w) == ("calculated", 1, 1, 100, 3)
    assert w["sam"].get("/students/me/progress").json()["results"][0]["percent"] == 100
    assert w["sue"].get("/students/me/progress").json() == {"results": []}
    assert w["alice"].post(f"/submissions/{sid}/unpublish", json={"reason": "A mistake.", "message": "Your marks are being checked again."}).status_code == 200
    assert co1(w)[0] == "no_data"
    assert w["sam"].get("/students/me/progress").json() == {"results": []}
