"""Records from before the upgrade: interruptions nobody had timed (migration 0013), and results that need a person's look
(`check-results`). Neither changes an academic record.

Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set (each run uses its own schema). Made-up people only."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from backend.app import cli
from backend.app.db import models as m
from backend.app.db.session import get_engine, new_session, set_engine
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_access import accept_all, world  # noqa: F401 (fixture)
from backend.tests.test_max_marks_integrity import aid, answer, everything, publish, sid, student_result, view
from backend.tests.test_migrations import alembic, db_url, schema, seed, snapshot, version  # noqa: F401 (fixture)

START = datetime(2026, 5, 4, 9, 0, tzinfo=timezone.utc)
DEADLINE = START + timedelta(hours=10)


def at(hours):
    return START + timedelta(hours=hours)


class Log:
    """One assessment waiting for approval at 0012, as an earlier version left it, and its audit rows."""

    def __init__(self, url, **values):
        self.engine = sa.create_engine(url)
        self.meta = sa.MetaData()
        self.meta.reflect(self.engine)
        t = self.meta.tables
        with self.engine.begin() as c:
            self.raw = c.execute(sa.select(t["assessments"].c.id).order_by(t["assessments"].c.created_at)).scalars().all()
            c.execute(t["assessments"].update().values(status="MATERIALS_APPROVED", uploads_interrupted_at=None))
            c.execute(t["assessments"].update().where(t["assessments"].c.id == self.raw[0]).values(
                **{"status": "DRAFT", "student_uploads_open": True, "uploads_close_at": DEADLINE, **values}))
            document = c.execute(sa.select(t["documents"].c.id).where(t["documents"].c.assessment_id == self.raw[0])).scalars().first()
            sub = c.execute(sa.select(t["subquestions"].c.id).join(t["questions"], t["questions"].c.id == t["subquestions"].c.question_id)
                            .where(t["questions"].c.assessment_id == self.raw[0])).scalars().first()
        self.ids = {"assessment": self.raw[0], "document": document, "subquestion": sub}

    def add(self, hours, action, payload=None, entity=None):
        entity = entity or action.split(".")[0]
        t = self.meta.tables["audit_logs"]
        new = uuid.uuid4()
        with self.engine.begin() as c:
            c.execute(t.insert(), {"id": new if self.engine.dialect.name == "postgresql" else new.hex, "created_at": at(hours),
                                   "actor": "Made-up", "action": action, "entity": entity,
                                   "entity_id": str(uuid.UUID(str(self.ids[entity]))), "payload": payload or {}})
        return self

    def settings(self, hours, **changes):
        return self.add(hours, "assessment.student_access_changed", {k: {"from": a, "to": b} for k, (a, b) in changes.items()})

    def since(self):
        t = self.meta.tables["assessments"]
        with self.engine.connect() as c:
            value = c.execute(sa.select(t.c.uploads_interrupted_at).where(t.c.id == self.raw[0])).scalar()
            others = c.execute(sa.select(t.c.uploads_interrupted_at).where(t.c.id != self.raw[0])).scalars().all()
        assert others and not any(others)  # never another assessment's
        return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


@pytest.fixture()
def at_0012(db_url):
    alembic("upgrade", "0012")
    seed(db_url)
    return db_url


# ---------- 0013 ----------
@pytest.mark.parametrize("change", ["subquestion.edited", "document.uploaded"])
def test_0013_takes_the_first_change_after_the_last_approval(at_0012, capsys, change):
    log = Log(at_0012).add(0, change).add(1, "assessment.approved").add(1.5, change).add(2, "assessment.approved")
    log.add(3, change).add(4, change)
    alembic("upgrade", "0013")
    assert version(at_0012) == "0013" and log.since() == at(3)
    out = capsys.readouterr().out
    assert "0013: 1 assessments were interrupted" in out and "more have" not in out


def test_0013_changes_nothing_else_and_adds_no_schema(at_0012):
    Log(at_0012).add(1, "assessment.approved").add(3, "subquestion.edited")
    before, shape = snapshot(at_0012), schema(at_0012)
    alembic("upgrade", "0013")
    keep = {t: [c[0] for c in spec["columns"] if (t, c[0]) != ("assessments", "uploads_interrupted_at")] for t, spec in shape.items()}
    after = snapshot(at_0012, keep)
    filled = snapshot(at_0012)
    assert schema(at_0012) == shape and filled["assessments"] != before["assessments"]
    assert {t: r for t, r in filled.items() if t != "assessments"} == {t: r for t, r in before.items() if t != "assessments"}
    alembic("downgrade", "0012")
    assert version(at_0012) == "0012" and snapshot(at_0012) == filled and schema(at_0012) == shape
    alembic("upgrade", "0013")  # and up again: the times stay
    assert snapshot(at_0012, keep) == after and snapshot(at_0012) == filled


def test_0013_counts_from_the_deadline_the_owner_set_since(at_0012):
    old, new = (START + timedelta(hours=5)).isoformat(), DEADLINE.isoformat()
    log = Log(at_0012).add(1, "assessment.approved").add(3, "subquestion.edited").settings(6, uploads_close_at=(old, new))
    log.settings(7, instructions=("a", "b"))
    alembic("upgrade", "0013")
    assert log.since() == at(6)


@pytest.mark.parametrize("case", ["never approved", "no change recorded", "switched on later", "deadline had passed",
                                  "deadline had passed, a new one since"])
def test_0013_leaves_empty_what_did_not_interrupt_anybody_or_is_not_known(at_0012, capsys, case):
    values = {"uploads_close_at": at(2)} if case == "deadline had passed" else {}
    log = Log(at_0012, **values)
    if case != "never approved":
        log.add(1, "assessment.approved")
    if case != "no change recorded":
        log.add(3, "subquestion.edited")
    if case == "switched on later":
        log.settings(4, student_uploads_open=(False, True))
    if case.endswith("since"):
        log.settings(4, uploads_close_at=(at(2).isoformat(), DEADLINE.isoformat()))
    before = snapshot(at_0012)
    alembic("upgrade", "0013")
    assert log.since() is None and snapshot(at_0012) == before
    assert "0013: 1 more have" in capsys.readouterr().out


@pytest.mark.parametrize("values", [{"status": "MATERIALS_APPROVED"}, {"student_uploads_open": False}, {"uploads_interrupted_at": at(9)}],
                         ids=["approved", "switched off", "already timed"])
def test_0013_does_not_touch_the_rest(at_0012, capsys, values):
    Log(at_0012, **values).add(1, "assessment.approved").add(3, "subquestion.edited")
    before = snapshot(at_0012)
    alembic("upgrade", "0013")
    assert snapshot(at_0012) == before and "0013:" not in capsys.readouterr().out


def test_0013_works_without_a_deadline(at_0012):
    log = Log(at_0012, uploads_close_at=None).add(1, "assessment.approved").add(3, "document.uploaded")
    alembic("upgrade", "0013")
    assert log.since() == at(3)


# ---------- check-results ----------
def second_published_sheet(w):
    """As earlier versions allowed: two sheets of one student in one assessment, both published."""
    accept_all(w["alice"], w["X"])
    assert publish(w).status_code == 200
    with new_session() as db:
        first = db.get(m.Submission, uuid.UUID(sid(w)))
        second = m.Submission(assessment_id=first.assessment_id, student_id=first.student_id, status="FINAL", filename="b.png",
                              storage_path=first.storage_path, file_sha256="0" * 64)
        db.add(second)
        db.flush()
        db.add(m.AssessmentResult(submission_id=second.id, ai_total=None, final_total=1.0, max_total=6.0, status="FINAL",
                                  overall_confidence=0.9, review_required=False, flags=[], published=True))
        db.commit()
        return str(second.id)


@pytest.fixture()
def report(monkeypatch, capsys):
    """What `check-results` prints. The test database has the current tables, but no alembic_version table."""
    monkeypatch.setattr(cli, "_migrated_engine", get_engine)
    return lambda: _report(capsys)


def _report(capsys):
    capsys.readouterr()
    assert cli.main(["check-results"]) == 0
    return capsys.readouterr().out


def test_two_published_results_of_one_student_are_listed_and_not_changed(world, report):
    second = second_published_sheet(world)
    assert len(student_result(world)) == 2  # the student sees both
    before = everything()
    out = report()
    assert sid(world) in out and second in out and "1 students have more than one published result" in out
    assert "R001" not in out and "Student" not in out
    assert everything() == before


def test_the_owner_ends_it_by_unpublishing_one_with_a_reason(world, report):
    second = second_published_sheet(world)
    r = world["alice"].post(f"/submissions/{second}/unpublish", json={"reason": "The other sheet counts", "message": "Your result is being checked again."})
    assert r.status_code == 200, r.text
    assert [x["final_total"] for x in student_result(world)] == [6]
    assert "0 students have more than one published result" in report()
    assert world["alice"].post(f"/submissions/{second}/publish").status_code in (409, 422)
    assert len(student_result(world)) == 1


def test_accepted_marks_that_nothing_had_judged_are_listed(world, report):
    """From before failed evaluations, and answers without an AI evaluator, proposed nothing."""
    assert "0 answers have final marks from accepting" in report()
    rid = uuid.UUID(answer(world)["id"])
    with new_session() as db:
        plan = db.query(m.EvaluationPlan).filter_by(response_id=rid, superseded=False).one()
        plan.status = "FAILED"
        db.add(m.HumanReview(response_id=rid, reviewer="Alice", action="ACCEPT", ai_marks=0.0, final_marks=0.0, max_marks=4.0))
        db.commit()
    assert answer(world)["accepted_failed_evaluation"]
    out = report()
    assert f"{sid(world)}" in out and "Q1a" in out and "1 answers have final marks from accepting" in out


def test_the_check_wants_a_migrated_database_and_changes_nothing(tmp_path, monkeypatch, capsys):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    alembic("upgrade", "0012")
    seed(url)
    before = snapshot(url)
    set_engine(sa.create_engine(url))
    assert cli.main(["check-results"]) == 1
    assert snapshot(url) == before
