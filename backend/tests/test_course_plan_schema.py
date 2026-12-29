"""Course plans (migration 0014): the database itself refuses what a plan may not contain, and a question takes its mapping
with it when it goes.

The rules are checked on a migrated database, not one made from the models. Runs on SQLite, and on PostgreSQL when
SNAPTIX_TEST_POSTGRES_URL is set. Made-up people only."""
import uuid

import pytest
import sqlalchemy as sa

from backend.app.db import models as m
from backend.app.db.session import new_session, set_engine
from backend.tests.account_helpers import client, db_engine, fast_hashing, make_user  # noqa: F401 (fixtures)
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_migrations import COURSE_PLAN_TABLES, alembic, db_url  # noqa: F401 (fixture)


def add(row) -> uuid.UUID:
    with new_session() as db:
        db.add(row)
        db.commit()
        return row.id


def refused(row) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        add(row)


def count(model) -> int:
    with new_session() as db:
        return db.query(model).count()


@pytest.fixture()
def ids(db_url):
    """Two faculty members with a plan each for the same subject, and one question."""
    alembic("upgrade", "head")
    engine = sa.create_engine(db_url)
    set_engine(engine)
    x = {"subject": add(m.Subject(code="CN", name="Computer Networks"))}
    for who in ("ada", "ben"):
        x[who] = add(m.User(name=who.title(), email=f"{who}@example.test", role="faculty"))
        x[f"{who}_plan"] = add(m.CoursePlan(subject_id=x["subject"], owner_user_id=x[who]))
    x["assessment"] = add(m.Assessment(subject_id=x["subject"], title="Quiz"))
    x["question"] = add(m.Question(assessment_id=x["assessment"], qid="Q1"))
    x["subquestion"] = add(m.SubQuestion(question_id=x["question"], full_id="Q1"))
    yield x
    engine.dispose()


def co(plan, code="CO1"):
    return m.CourseOutcome(plan_id=plan, code=code, description="Made-up outcome")


def po(plan, code="PO1", kind="PO"):
    return m.ProgrammeOutcome(plan_id=plan, code=code, kind=kind, description="Made-up outcome")


def test_a_faculty_member_has_one_plan_for_a_subject(ids):
    refused(m.CoursePlan(subject_id=ids["subject"], owner_user_id=ids["ada"]))
    add(m.CoursePlan(subject_id=add(m.Subject(code="OS", name="Operating Systems")), owner_user_id=ids["ada"]))


def test_a_plan_for_each_term_and_no_term_is_one_of_them(ids):
    """NULLs are distinct in a unique constraint, so the constraint is on term_key, which is never NULL."""
    def plan(**term):
        return m.CoursePlan(subject_id=ids["subject"], owner_user_id=ids["ada"], **term)
    refused(plan(academic_year=None, semester=None))
    add(plan(academic_year="2026-27", semester="Sem 1"))
    add(plan(academic_year="2027-28", semester="Sem 1"))
    add(plan(academic_year="2026-27"))
    add(plan(semester="2026-27"))  # a semester is no year, even with the same text
    for same in ({"academic_year": "2026-27", "semester": " sem  1"}, {"semester": "ＳＥＭ 1", "academic_year": "2026-27"}, {"academic_year": "2026-27"}):
        refused(plan(**same))


def test_the_term_key_follows_every_change_of_the_term(ids):
    keys = []
    with new_session() as db:
        plan = db.get(m.CoursePlan, ids["ada_plan"])
        for field, value in (("semester", "Sem 1"), ("academic_year", "Y1"), ("semester", None), ("academic_year", None)):
            setattr(plan, field, value)
            keys.append(plan.term_key)
    assert keys == ["\nsem 1", "y1\nsem 1", "y1\n", ""]


def programme(owner, name="B.E. Computer"):
    return m.Programme(owner_user_id=owner, institution="Example College", department="Computer", name=name)


def test_a_programme_exists_once_for_its_owner_whatever_its_case(ids):
    add(programme(ids["ada"]))
    refused(programme(ids["ada"], " b.e.  COMPUTER "))
    add(programme(ids["ada"], "B.E. Electronics"))
    add(programme(ids["ben"]))


def test_a_plan_is_part_of_its_owners_programme_only_and_the_programme_stays_while_it_has_plans(ids):
    adas, bens = add(programme(ids["ada"])), add(programme(ids["ben"]))

    def put(value):
        with new_session() as db:
            db.execute(sa.update(m.CoursePlan).where(m.CoursePlan.id == ids["ada_plan"]).values(programme_id=value))
            db.commit()
    with pytest.raises(sa.exc.IntegrityError):
        put(bens)
    put(adas)
    with new_session() as db, pytest.raises(sa.exc.IntegrityError):
        db.execute(sa.delete(m.Programme).where(m.Programme.id == adas))
        db.commit()
    put(None)
    with new_session() as db:
        db.execute(sa.delete(m.Programme).where(m.Programme.id == adas))
        db.commit()
    assert count(m.Programme) == 1


def test_the_method_is_empty_or_one_of_the_two(ids):
    def choose(value):
        with new_session() as db:
            db.execute(sa.update(m.CoursePlan).where(m.CoursePlan.id == ids["ada_plan"]).values(po_method=value))
            db.commit()
    with new_session() as db:
        assert db.get(m.CoursePlan, ids["ada_plan"]).po_method is None
    for value in ("weighted_mean", "scaled_strength", None):
        choose(value)
    with pytest.raises(sa.exc.IntegrityError):
        choose("average")


@pytest.mark.parametrize("field", ["co_target_level", "po_target_level"])
def test_a_target_level_is_empty_or_above_0_and_at_most_3(ids, field):
    def put(value):
        with new_session() as db:
            db.execute(sa.update(m.CoursePlan).where(m.CoursePlan.id == ids["ada_plan"]).values({field: value}))
            db.commit()
    with new_session() as db:
        assert getattr(db.get(m.CoursePlan, ids["ada_plan"]), field) is None
    for value in (0.01, 3, None):
        put(value)
    for value in (0, -1, 3.01):
        with pytest.raises(sa.exc.IntegrityError):
            put(value)


def test_a_weight_is_above_0_and_at_most_100_exists_once_and_goes_with_its_plan_or_assessment(ids):
    def weight(value, plan="ada_plan"):
        return m.AssessmentWeight(plan_id=ids[plan], assessment_id=ids["assessment"], weight=value)
    for value in (0, -1, 100.5, None):
        refused(weight(value))
    add(weight(100))
    refused(weight(1))
    add(weight(1, "ben_plan"))
    with new_session() as db:
        db.delete(db.get(m.CoursePlan, ids["ada_plan"]))
        db.commit()
    assert count(m.AssessmentWeight) == 1
    with new_session() as db:
        db.execute(sa.delete(m.Assessment).where(m.Assessment.id == ids["assessment"]))
        db.commit()
    assert count(m.AssessmentWeight) == 0 and count(m.CoursePlan) == 1


def test_a_new_plan_has_no_attainment_rule(ids):
    with new_session() as db:
        plan = db.get(m.CoursePlan, ids["ada_plan"])
        assert (plan.target_percent, plan.level1_percent, plan.level2_percent, plan.level3_percent) == (None,) * 4


def set_rule(plan, rule) -> None:
    with new_session() as db:
        db.execute(sa.update(m.CoursePlan).where(m.CoursePlan.id == plan).values(
            dict(zip(("target_percent", "level1_percent", "level2_percent", "level3_percent"), rule))))
        db.commit()


@pytest.mark.parametrize("rule", [(1, 2, 3, 4), (100, 0.5, 99.5, 100), (None,) * 4])
def test_a_complete_rule_in_order_is_stored_and_can_be_cleared(ids, rule):
    set_rule(ids["ada_plan"], (11, 12, 13, 14))
    set_rule(ids["ada_plan"], rule)
    with new_session() as db:
        plan = db.get(m.CoursePlan, ids["ada_plan"])
        assert (plan.target_percent, plan.level1_percent, plan.level2_percent, plan.level3_percent) == rule


@pytest.mark.parametrize("rule", [
    (None, 2, 3, 4), (1, None, 3, 4), (1, 2, None, 4), (1, 2, 3, None), (1, None, None, None),  # not all
    (0, 2, 3, 4), (-1, 2, 3, 4), (100.5, 2, 3, 4),  # the target is above 0 and at most 100
    (1, 0, 3, 4), (1, 3, 3, 4), (1, 2, 4, 4), (1, 4, 3, 2), (1, 2, 3, 100.5)])  # the levels rise from above 0 to at most 100
def test_half_a_rule_or_one_out_of_order_is_refused(ids, rule):
    with pytest.raises(sa.exc.IntegrityError):
        set_rule(ids["ada_plan"], rule)


@pytest.mark.parametrize("make", [co, po])
def test_a_code_is_used_once_in_a_plan_whatever_its_case(ids, make):
    add(make(ids["ada_plan"], "XO1"))
    for same in ("XO1", "xo1", " Xo1 ", "ＸＯ１"):
        refused(make(ids["ada_plan"], same))
    add(make(ids["ada_plan"], "XO2"))
    add(make(ids["ben_plan"], "XO1"))  # another person's plan


def test_a_renamed_outcome_cannot_take_a_code_in_use(ids):
    add(co(ids["ada_plan"], "CO1"))
    second = add(co(ids["ada_plan"], "CO2"))
    with new_session() as db:
        db.get(m.CourseOutcome, second).code = "co1"
        with pytest.raises(sa.exc.IntegrityError):
            db.commit()


def test_programme_outcomes_are_po_or_pso_and_share_their_codes(ids):
    add(po(ids["ada_plan"], "X1", "PO"))
    add(po(ids["ada_plan"], "X2", "PSO"))
    refused(po(ids["ada_plan"], "X1", "PSO"))
    refused(po(ids["ada_plan"], "X3", "CO"))


def test_a_mapping_has_strength_1_2_or_3_and_exists_once(ids):
    c, p = add(co(ids["ada_plan"])), add(po(ids["ada_plan"]))
    for strength in (0, 4, -1):
        refused(m.OutcomeMapping(course_outcome_id=c, programme_outcome_id=p, strength=strength))
    add(m.OutcomeMapping(course_outcome_id=c, programme_outcome_id=p, strength=3))
    refused(m.OutcomeMapping(course_outcome_id=c, programme_outcome_id=p, strength=1))


def test_a_question_has_at_most_one_outcome_in_a_plan_and_it_is_the_plans_own(ids):
    first, second = add(co(ids["ada_plan"], "CO1")), add(co(ids["ada_plan"], "CO2"))
    other = add(co(ids["ben_plan"], "CO1"))
    refused(m.QuestionOutcome(subquestion_id=ids["subquestion"], plan_id=ids["ada_plan"], course_outcome_id=other))
    add(m.QuestionOutcome(subquestion_id=ids["subquestion"], plan_id=ids["ada_plan"], course_outcome_id=first))
    refused(m.QuestionOutcome(subquestion_id=ids["subquestion"], plan_id=ids["ada_plan"], course_outcome_id=second))
    add(m.QuestionOutcome(subquestion_id=ids["subquestion"], plan_id=ids["ben_plan"], course_outcome_id=other))


# ---------- when questions, outcomes and plans go ----------
def mapped(plan, code="CO1", sq=None, x=None) -> uuid.UUID:
    outcome = add(co(plan, code))
    add(m.QuestionOutcome(subquestion_id=sq or x["subquestion"], plan_id=plan, course_outcome_id=outcome))
    return outcome


def test_a_removed_question_takes_its_mappings_with_it_and_a_new_one_starts_without(ids):
    mapped(ids["ada_plan"], x=ids)
    mapped(ids["ben_plan"], x=ids)
    kept = add(m.SubQuestion(question_id=ids["question"], key="b", full_id="Q1b"))
    with new_session() as db:
        plan, outcome = db.query(m.CourseOutcome.plan_id, m.CourseOutcome.id).first()
    add(m.QuestionOutcome(subquestion_id=kept, plan_id=plan, course_outcome_id=outcome))
    with new_session() as db:
        db.delete(db.get(m.SubQuestion, ids["subquestion"]))
        db.commit()
        assert [q.subquestion_id for q in db.query(m.QuestionOutcome)] == [kept]
    add(m.SubQuestion(question_id=ids["question"], full_id="Q1"))  # read again under the same number
    assert count(m.QuestionOutcome) == 1 and count(m.CourseOutcome) == 2


def test_removing_a_whole_question_does_not_fail_on_a_mapping(ids):
    mapped(ids["ada_plan"], x=ids)
    with new_session() as db:
        db.delete(db.get(m.Question, ids["question"]))
        db.commit()
    assert count(m.SubQuestion) == count(m.QuestionOutcome) == 0 and count(m.CourseOutcome) == 1


def test_a_removed_outcome_takes_its_mappings_and_leaves_the_question(ids):
    outcome, p = mapped(ids["ada_plan"], x=ids), add(po(ids["ada_plan"]))
    add(m.OutcomeMapping(course_outcome_id=outcome, programme_outcome_id=p, strength=2))
    with new_session() as db:
        db.delete(db.get(m.CourseOutcome, outcome))
        db.commit()
    assert count(m.QuestionOutcome) == count(m.OutcomeMapping) == 0
    assert count(m.SubQuestion) == count(m.ProgrammeOutcome) == 1


def test_a_removed_plan_takes_only_what_is_its_own(ids):
    outcome, p = mapped(ids["ada_plan"], x=ids), add(po(ids["ada_plan"]))
    add(m.OutcomeMapping(course_outcome_id=outcome, programme_outcome_id=p, strength=2))
    bens = mapped(ids["ben_plan"], x=ids)
    with new_session() as db:
        db.delete(db.get(m.CoursePlan, ids["ada_plan"]))
        db.commit()
        assert db.query(m.CoursePlan.id).all() == [(ids["ben_plan"],)] and db.query(m.CourseOutcome.id).all() == [(bens,)]
        assert db.query(m.QuestionOutcome.course_outcome_id).all() == [(bens,)]
    assert count(m.ProgrammeOutcome) == count(m.OutcomeMapping) == 0
    assert count(m.SubQuestion) == count(m.Subject) == 1 and count(m.User) == 2


@pytest.mark.parametrize("model, key", [(m.User, "ada"), (m.Subject, "subject")])
def test_an_account_or_subject_with_a_plan_cannot_be_deleted(ids, model, key):
    with new_session() as db:
        db.query(m.Assessment).delete()
        db.commit()
        with pytest.raises(sa.exc.IntegrityError):
            db.execute(sa.delete(model).where(model.id == ids[key]))


def test_material_uploaded_again_keeps_each_question_and_its_mapping(world):
    alice = world["alice"]
    aid = alice.post("/assessments", json={"subject_code": "CN", "subject_name": "Computer Networks", "title": "Quiz Z"}).json()["id"]

    def upload(kind, text):
        r = alice.post(f"/assessments/{aid}/documents", data={"kind": kind}, files={"file": ("new.txt", text.encode())})
        assert r.status_code == 201, r.text

    def questions():
        with new_session() as db:
            return {sq.full_id: (sq.id, sq.text) for sq in
                    db.query(m.SubQuestion).join(m.Question).filter(m.Question.assessment_id == uuid.UUID(aid))}

    upload("question_paper", "Q1(a) Define a socket. [2 marks]\nQ1(b) Define a port. [2 marks]\n")
    before = questions()
    with new_session() as db:
        subject = db.get(m.Assessment, uuid.UUID(aid)).subject_id
    plan = add(m.CoursePlan(subject_id=subject, owner_user_id=world["ids"]["alice"]))
    outcome = mapped(plan, sq=before["Q1a"][0])

    upload("question_paper", "Q1(a) Define a TCP socket. [3 marks]\nQ2 Define a frame. [2 marks]\n")  # Q1a changed, Q1b left out
    upload("model_answer", "Q1(a) An address and a port.\n")
    upload("rubric", "Q1(a)\n- Names the address (1 mark)\n- Names the port (2 marks)\n")

    after = questions()
    assert after["Q1a"][0] == before["Q1a"][0] and "TCP socket" in after["Q1a"][1]  # the same question, edited
    assert after["Q1b"] == before["Q1b"]  # a question the new paper leaves out stays, as before course plans
    with new_session() as db:
        assert db.query(m.QuestionOutcome.subquestion_id, m.QuestionOutcome.course_outcome_id).all() == [(before["Q1a"][0], outcome)]


# ---------- the models say what the migration did ----------
def rules(url) -> dict:
    engine = sa.create_engine(url)
    insp = sa.inspect(engine)
    out = {t: {"checks": sorted((c["name"], c["sqltext"]) for c in insp.get_check_constraints(t)),
               "unique": sorted(tuple(u["column_names"]) for u in insp.get_unique_constraints(t)),
               "indexes": sorted((i["name"], tuple(i["column_names"])) for i in insp.get_indexes(t)),
               "foreign_keys": sorted((tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"]),
                                       f["options"].get("ondelete")) for f in insp.get_foreign_keys(t))}
           for t in COURSE_PLAN_TABLES | {"programmes", "assessment_weights"}}
    engine.dispose()
    return out


def test_tables_made_from_the_models_have_the_same_rules_as_migrated_ones(db_url):
    """`alembic check` does not compare CHECK constraints, and most tests make their tables from the models."""
    alembic("upgrade", "head")
    migrated = rules(db_url)
    assert migrated["course_plans"]["checks"] and migrated["question_outcomes"]["unique"]
    engine = sa.create_engine(db_url)
    m.Base.metadata.drop_all(engine)
    m.Base.metadata.create_all(engine)
    engine.dispose()
    assert rules(db_url) == migrated
