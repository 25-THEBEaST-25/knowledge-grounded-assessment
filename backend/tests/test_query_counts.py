"""Pages whose number of database queries once grew with what they show (docs/performance.md). Each is asked with little and with much of it:
the number must stay the same, and the answers right. The dashboard's test is in test_workflow_audit, attainment's in test_attainment and
test_class_results. On SQLite, and on PostgreSQL when configured."""
import uuid
from datetime import timedelta

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import upload_pause
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_attainment import counting, give_rubric, link, sheet
from backend.tests.test_course_plans_api import add_questions, new_assessment, w  # noqa: F401 (fixture)


def asked(engine, who, url) -> tuple:
    with counting(engine) as statements:
        r = who.get(url)
    assert r.status_code == 200, r.text
    return len(statements), r.json()


def permit(assessment: str, sheet_id: str, *, days: float = 1, **changes) -> None:
    with new_session() as db:
        sub = db.get(m.Submission, uuid.UUID(sheet_id))
        db.add(m.ReplacementPermission(assessment_id=uuid.UUID(assessment), student_id=sub.student_id, submission_id=sub.id, reason="Torn page",
                                       closes_at=upload_pause.now() + timedelta(days=days), **changes))
        db.commit()


def give_material(question: str) -> None:
    give_rubric(question, 0.5, 0.5)
    with new_session() as db:
        db.add(m.ModelAnswer(subquestion_id=uuid.UUID(question), text="A model answer"))
        db.commit()


def test_the_roster(w, db_engine):
    sheets = {roll: sheet(w["A"], roll, {}, status="NEEDS_REVIEW") for roll in ("R1", "R2", "R3")}
    url = f"/assessments/{w['A']}/students"
    few, _ = asked(db_engine, w["alice"], url)
    for i in range(4, 34):
        sheets[f"R{i}"] = sheet(w["A"], f"R{i}", {}, status="NEEDS_REVIEW")
    permit(w["A"], sheets["R2"])
    permit(w["A"], sheets["R3"], days=-1)  # over
    permit(w["A"], sheets["R4"], withdrawn_at=upload_pause.now())
    permit(w["A"], sheets["R5"], new_submission_id=uuid.UUID(sheets["R6"]))  # used
    many, rows = asked(db_engine, w["alice"], url)
    assert many == few and len(rows) == 33
    assert [r["roll_no"] for r in rows if "replacement" in r] == ["R2"]
    assert next(r for r in rows if r["roll_no"] == "R2")["replacement"]["reason"] == "Torn page"


def test_the_assessment_page(w, db_engine):
    url = f"/assessments/{w['A']}"
    give_material(w["qa"]["Q1b"])
    sheet(w["A"], "R0", {})  # with the first sheet the page also looks up what students were shown
    with new_session() as db:  # and compares it with the questions as they are now
        db.add(m.AuditLog(actor="Alice", action="assessment.approved", entity="assessment", entity_id=w["A"], payload={"questions_version": "another"}))
        db.commit()
    few, _ = asked(db_engine, w["alice"], url)
    more = add_questions(w["A"], **{f"Q{i}": 1 for i in range(2, 22)})
    for q in more.values():
        give_material(q)
    sheet(w["A"], "R1", {more["Q3"]: 1, more["Q4"]: None})  # decided by a person; not marked at all
    sheet(w["A"], "R2", {more["Q5"]: None}, rubric={w["qa"]["Q1a"]: 4})  # Q1a is not on this sheet
    with new_session() as db:  # scored by the AI only
        r = db.query(m.StudentResponse).filter_by(subquestion_id=uuid.UUID(more["Q5"])).one()
        c = db.query(m.RubricCriterion).join(m.Rubric).filter(m.Rubric.subquestion_id == uuid.UUID(more["Q5"])).first()
        db.add(m.CriterionScore(response_id=r.id, criterion_id=c.id, awarded=0, max_marks=0.5))
        db.commit()
    many, page = asked(db_engine, w["alice"], url)
    assert many == few
    items = {i["full_id"]: i for i in page["items"]}
    assert len(items) == 22 and [name for name, i in items.items() if i["marked"]] == ["Q3", "Q5"]
    assert page["questions_changed_since_shown"] is True
    assert items["Q3"]["model_answer"] == "A model answer" and [c["max_marks"] for c in items["Q3"]["rubric"]] == [0.5, 0.5]
    assert items["Q1a"]["issues"] == ["MODEL_ANSWER_MISSING", "RUBRIC_MISSING"] and items["Q1a"]["rubric"] is None


def test_a_students_results(w, db_engine):
    sheet(w["A"], "SAM", {w["qa"]["Q1a"]: 3, w["qa"]["Q1b"]: 1})
    link("SAM", w["ids"]["sam"])
    give_rubric(w["qa"]["Q1b"], 2)
    few, first = asked(db_engine, w["sam"], "/students/me/results")
    assert first == [{"assessment": "Quiz A", "final_total": 4, "max_total": 6, "questions": [
        {"subquestion": "Q1a", "question_text": "Text of Q1a?", "final_marks": 3, "max_marks": 4, "comment": "c", "criteria": []},
        {"subquestion": "Q1b", "question_text": "Text of Q1b?", "final_marks": 1, "max_marks": 2, "comment": "c",
         "criteria": [{"description": "Made up", "max_marks": 2}]}]}]
    for i in range(1, 7):
        a = new_assessment(w["alice"], f"Quiz {i}")
        questions = add_questions(a, **{f"Q{n}": 2 for n in range(1, 9)})
        for q in questions.values():
            give_rubric(q, 1, 1)
        sheet(a, "SAM", {q: i % 3 for q in questions.values()}, at=i)
        sheet(a, "OTHER", {q: 2 for q in questions.values()}, at=i)
    hidden = new_assessment(w["alice"], "Hidden")
    sheet(hidden, "SAM", {next(iter(add_questions(hidden, Q1=1).values())): 1}, published=False, at=9)
    sheet(w["A"], "SAM", {w["qa"]["Q1a"]: 4}, at=10, maxima={w["qa"]["Q1a"]: 4})  # an older version allowed two published sheets: both stay
    many, all_ = asked(db_engine, w["sam"], "/students/me/results")
    assert many == few
    assert [(r["assessment"], r["final_total"], len(r["questions"])) for r in all_] == [
        ("Quiz A", 4, 2), *((f"Quiz {i}", 8 * (i % 3), 8) for i in range(1, 7)), ("Quiz A", 4, 1)]
    assert all_[1]["questions"][0]["criteria"] == [{"description": "Made up", "max_marks": 1}] * 2
