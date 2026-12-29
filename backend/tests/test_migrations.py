"""Migrations 0003 (accounts and sessions), 0004 (roll keys, invitation emails, password resets) and 0005 (account
ids on audit rows and reviews) keep every existing row and value, assign nothing, and are undone exactly.

Every table that exists at 0002 is filled with made-up rows (two per table, foreign keys linked), then compared column
by column after the upgrade, and compared with its schema after the downgrade. Runs on SQLite, and on PostgreSQL when
SNAPTIX_TEST_POSTGRES_URL is set (each run uses its own schema and drops it)."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from backend.app.db import models as m
from backend.tests.account_helpers import PG_URL

BACKEND = Path(__file__).resolve().parents[1]
NEW_TABLES = {"sessions", "invites", "assessment_members"}
NEW_USER_COLUMNS = {"password_hash", "is_active", "password_changed_at", "last_login_at"}


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(
    not PG_URL, reason="set SNAPTIX_TEST_POSTGRES_URL to a scratch database"))])
def db_url(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'migrations.db'}"
        monkeypatch.setenv("DATABASE_URL", url)
        yield url
        return
    schema = f"m_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(PG_URL)
    with admin.begin() as c:
        c.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    url = f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}"
    monkeypatch.setenv("DATABASE_URL", url)
    try:
        yield url
    finally:
        with admin.begin() as c:
            c.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def alembic(action: str, revision: str) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    getattr(command, action)(cfg, revision)


CHECKED = {  # columns whose values a CHECK limits (0014, 0015, 0017)
    ("course_plans", "po_method"): ("weighted_mean", "scaled_strength"),
    ("course_plans", "level1_percent"): (3.25, 4.25), ("course_plans", "level2_percent"): (5.25, 6.25),
    ("course_plans", "level3_percent"): (7.25, 8.25), ("programme_outcomes", "kind"): ("PO", "PSO"),
    ("course_plans", "co_target_level"): (1.25, 2.25), ("course_plans", "po_target_level"): (1.5, 2.5),
    ("outcome_mappings", "strength"): (1, 3)}


def _value(column: sa.Column, i: int, parents: dict, dialect: str):
    if (column.table.name, column.name) in CHECKED:
        return CHECKED[column.table.name, column.name][i]
    if column.name == "id":  # SQLite stores Uuid as 32 hex characters, which reflection reports as CHAR(32)
        return uuid.uuid4() if dialect == "postgresql" else uuid.uuid4().hex
    if column.foreign_keys:
        target = next(f.column.table.name for f in column.foreign_keys if f.column.name == "id")
        if column.nullable and i == 1:
            return None
        return parents[target][i]
    t = column.type
    if isinstance(t, sa.Uuid):
        return uuid.uuid4()
    if isinstance(t, sa.Boolean):
        return i == 0
    if isinstance(t, sa.Integer):
        return 10 + i
    if isinstance(t, sa.Float):
        return 2.25 + i
    if isinstance(t, sa.DateTime):
        return datetime(2026, 3, 1 + i, 9, 30, tzinfo=timezone.utc)
    if isinstance(t, sa.JSON):
        return {"row": i, "note": "made-up ✓"}
    if isinstance(t, sa.String) and t.length:
        return f"{column.table.name[:8]}.{column.name[:12]}.{i}"[: t.length]
    return f"Made-up text {column.table.name}.{column.name} #{i} — äöü ✓"


def seed(url: str) -> None:
    """Two rows in every table, children linked to parents; the second row leaves nullable links empty."""
    engine = sa.create_engine(url)
    meta = sa.MetaData()
    meta.reflect(engine)
    parents: dict = {}
    with engine.begin() as c:
        for table in meta.sorted_tables:
            if table.name == "alembic_version":
                continue
            rows = [{col.name: _value(col, i, parents, engine.dialect.name) for col in table.columns}
                    for i in range(2)]
            c.execute(table.insert(), rows)
            parents[table.name] = [r["id"] for r in rows]
    engine.dispose()


def snapshot(url: str, columns: dict | None = None) -> dict:
    """{table: sorted rows} of every table except alembic_version, limited to `columns` when given."""
    engine = sa.create_engine(url)
    meta = sa.MetaData()
    meta.reflect(engine)
    out = {}
    with engine.connect() as c:
        for table in meta.sorted_tables:
            if table.name == "alembic_version" or (columns is not None and table.name not in columns):
                continue
            names = sorted(columns[table.name] if columns else table.columns.keys())
            rows = c.execute(sa.select(*[table.c[n] for n in names])).all()
            out[table.name] = sorted((tuple(repr(v) for v in row) for row in rows))
    engine.dispose()
    return out


def schema(url: str) -> dict:
    engine = sa.create_engine(url)
    insp = sa.inspect(engine)
    out = {t: {"columns": sorted((c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(t)),
               "indexes": sorted((i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in insp.get_indexes(t)),
               "foreign_keys": sorted((tuple(f["constrained_columns"]), f["referred_table"])
                                      for f in insp.get_foreign_keys(t))}
           for t in insp.get_table_names() if t != "alembic_version"}
    engine.dispose()
    return out


def version(url: str) -> str:
    engine = sa.create_engine(url)
    with engine.connect() as c:
        v = c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    engine.dispose()
    return v


def test_0003_keeps_every_existing_value_and_assigns_nothing(db_url):
    alembic("upgrade", "0002")
    seed(db_url)
    before = snapshot(db_url)
    assert len(before) == 20 and all(len(rows) == 2 for rows in before.values())
    columns_0002 = {t: [c[0] for c in spec["columns"]] for t, spec in schema(db_url).items()}

    alembic("upgrade", "0003")

    assert version(db_url) == "0003"
    assert snapshot(db_url, columns_0002) == before
    after = snapshot(db_url)
    assert set(after) == set(before) | NEW_TABLES
    assert all(after[t] == [] for t in NEW_TABLES)  # no session, invitation or assessment owner was created
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        users = c.execute(sa.text("SELECT password_hash, is_active, password_changed_at, last_login_at FROM users")).all()
        linked = c.execute(sa.text("SELECT COUNT(*) FROM students WHERE user_id IS NOT NULL")).scalar()
    engine.dispose()
    # Existing users rows get no password (so they cannot log in) and are not deactivated.
    assert [tuple(u) for u in users] == [(None, True, None, None)] * 2
    assert linked == 1  # the seeded link is kept as it was; nothing new is linked


def test_0003_downgrade_restores_the_0002_data_and_schema_exactly(db_url):
    alembic("upgrade", "0002")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0003")
    alembic("downgrade", "0002")
    assert version(db_url) == "0002"
    assert snapshot(db_url) == before
    assert schema(db_url) == shape
    alembic("upgrade", "0003")
    assert version(db_url) == "0003"


def test_0003_refuses_an_account_linked_to_two_students_and_changes_nothing(db_url):
    alembic("upgrade", "0002")
    seed(db_url)
    engine = sa.create_engine(db_url)
    with engine.begin() as c:
        user_id = c.execute(sa.text("SELECT user_id FROM students WHERE user_id IS NOT NULL")).scalar()
        c.execute(sa.text("UPDATE students SET user_id = :u"), {"u": user_id})
    engine.dispose()
    before, shape = snapshot(db_url), schema(db_url)
    with pytest.raises(RuntimeError, match="linked to more than one student"):
        alembic("upgrade", "0003")
    assert version(db_url) == "0002"
    assert snapshot(db_url) == before and schema(db_url) == shape


def test_the_migrated_schema_matches_the_models(db_url):
    alembic("upgrade", "head")
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), m.Base.metadata)
    engine.dispose()
    assert diff == []


def test_one_account_per_roll_number_is_enforced_after_the_upgrade(db_url):
    alembic("upgrade", "head")
    engine = sa.create_engine(db_url)
    uid, now = uuid.uuid4(), datetime.now(timezone.utc)
    with engine.begin() as c:
        c.execute(m.User.__table__.insert(), {"id": uid, "created_at": now, "name": "A", "email": "a@example.test",
                                              "role": "student", "is_active": True})
        c.execute(m.Student.__table__.insert(), {"id": uuid.uuid4(), "created_at": now, "roll_no": "R1", "roll_key": "r1",
                                                 "name": "A", "user_id": uid})
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as c:
        c.execute(m.Student.__table__.insert(), {"id": uuid.uuid4(), "created_at": now, "roll_no": "R2", "roll_key": "r2",
                                                 "name": "B", "user_id": uid})
    engine.dispose()


# ---------- 0004: roll keys, invitation emails, password resets ----------
def _columns(url):
    return {t: [c[0] for c in spec["columns"]] for t, spec in schema(url).items()}


def _rename_students(url, first, second):
    engine = sa.create_engine(url)
    with engine.begin() as c:
        ids = [r[0] for r in c.execute(sa.text("SELECT id FROM students ORDER BY roll_no")).all()]
        for _id, roll in zip(ids, (first, second)):
            c.execute(sa.text("UPDATE students SET roll_no = :r WHERE id = :i"), {"r": roll, "i": _id})
    engine.dispose()


def _rolls(url):
    engine = sa.create_engine(url)
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT roll_no, roll_key FROM students ORDER BY roll_no")).all()
    engine.dispose()
    return [tuple(r) for r in rows]


def test_0004_keeps_every_existing_value_and_fills_the_roll_keys(db_url):
    alembic("upgrade", "0003")
    seed(db_url)
    _rename_students(db_url, " 21CS-ÄB001 ", "Ｒ００２")  # realistic: spaces, a non-ASCII letter, full-width digits
    before, columns_0003 = snapshot(db_url), _columns(db_url)
    alembic("upgrade", "0004")
    assert version(db_url) == "0004"
    assert snapshot(db_url, columns_0003) == before  # roll_no and everything else exactly as before
    assert _rolls(db_url) == [(" 21CS-ÄB001 ", "21cs-äb001"), ("Ｒ００２", "r002")]
    after = snapshot(db_url)
    assert after["password_resets"] == []
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM invites WHERE email IS NOT NULL")).scalar() == 0
    engine.dispose()


def test_0004_downgrade_restores_the_0003_data_and_schema_exactly(db_url):
    alembic("upgrade", "0003")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0004")
    alembic("downgrade", "0003")
    assert version(db_url) == "0003"
    assert snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0004")
    assert version(db_url) == "0004"


@pytest.mark.parametrize("first, second", [("R001", "r001"), ("Ｒ００１", "r001"), ("R001 ", "r001")])
def test_0004_refuses_roll_numbers_that_differ_only_in_case_or_width_and_changes_nothing(db_url, first, second):
    alembic("upgrade", "0003")
    seed(db_url)
    _rename_students(db_url, first, second)
    before, shape = snapshot(db_url), schema(db_url)
    with pytest.raises(RuntimeError, match="1 roll number.*does not guess"):
        alembic("upgrade", "0004")
    assert version(db_url) == "0003"
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0005: account ids on audit rows and reviews ----------
def _fk_engine(url):
    engine = sa.create_engine(url)
    if url.startswith("sqlite"):
        sa.event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    return engine


def test_0005_keeps_every_existing_value_and_links_no_existing_row_to_an_account(db_url):
    alembic("upgrade", "0004")
    seed(db_url)
    before, columns_0004 = snapshot(db_url), _columns(db_url)
    alembic("upgrade", "0005")
    assert version(db_url) == "0005"
    assert snapshot(db_url, columns_0004) == before  # names and everything else exactly as before
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM audit_logs WHERE actor_user_id IS NOT NULL")).scalar() == 0
        assert c.execute(sa.text("SELECT COUNT(*) FROM human_reviews WHERE reviewer_user_id IS NOT NULL")).scalar() == 0
        assert c.execute(sa.text("SELECT COUNT(*) FROM audit_logs")).scalar() == len(before["audit_logs"]) > 0
    engine.dispose()


def test_0005_downgrade_restores_the_0004_data_and_schema_exactly(db_url):
    alembic("upgrade", "0004")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0005")
    alembic("downgrade", "0004")
    assert version(db_url) == "0004"
    assert snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0005")
    assert version(db_url) == "0005"


def test_0005_account_ids_must_name_an_account_and_named_accounts_cannot_be_deleted(db_url):
    alembic("upgrade", "head")
    engine = _fk_engine(db_url)
    uid, now = uuid.uuid4(), datetime.now(timezone.utc)
    row = {"created_at": now, "actor": "A", "action": "x", "entity": "user", "entity_id": "1", "payload": {}}
    with engine.begin() as c:
        c.execute(m.User.__table__.insert(), {"id": uid, "created_at": now, "name": "A", "email": "a@example.test",
                                              "role": "faculty", "is_active": True})
        c.execute(m.AuditLog.__table__.insert(), {**row, "id": uuid.uuid4(), "actor_user_id": uid})
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as c:
        c.execute(m.AuditLog.__table__.insert(), {**row, "id": uuid.uuid4(), "actor_user_id": uuid.uuid4()})
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as c:
        c.execute(m.User.__table__.delete().where(m.User.__table__.c.id == uid))
    engine.dispose()


# ---------- 0006: no AI marks when the evaluation failed ----------
def test_0006_keeps_every_existing_value_and_allows_missing_ai_marks(db_url):
    alembic("upgrade", "0005")
    seed(db_url)
    before = snapshot(db_url)
    alembic("upgrade", "0006")
    assert version(db_url) == "0006"
    assert snapshot(db_url) == before
    nullable = {(t, c["name"]): c["nullable"] for t in ("human_reviews", "assessment_results")
                for c in sa.inspect(sa.create_engine(db_url)).get_columns(t)}
    assert nullable[("human_reviews", "ai_marks")] and nullable[("assessment_results", "ai_total")]


def test_0006_downgrade_restores_the_0005_data_and_schema_exactly(db_url):
    alembic("upgrade", "0005")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0006")
    alembic("downgrade", "0005")
    assert version(db_url) == "0005"
    assert snapshot(db_url) == before and schema(db_url) == shape


def test_0006_downgrade_refuses_to_invent_zero_marks_and_changes_nothing(db_url):
    alembic("upgrade", "0005")
    seed(db_url)
    alembic("upgrade", "0006")
    engine = sa.create_engine(db_url)
    with engine.begin() as c:
        c.execute(sa.text("UPDATE human_reviews SET ai_marks = NULL WHERE ai_marks = (SELECT MIN(ai_marks) FROM human_reviews)"))
    engine.dispose()
    before, shape = snapshot(db_url), schema(db_url)
    with pytest.raises(RuntimeError, match="invent 0 marks"):
        alembic("downgrade", "0005")
    assert version(db_url) == "0006" and snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0007: student access and roster ----------
def test_0007_keeps_every_existing_value_and_opens_nothing_to_students(db_url):
    alembic("upgrade", "0006")
    seed(db_url)
    before = snapshot(db_url)
    alembic("upgrade", "0007")
    assert version(db_url) == "0007"
    old_columns = {t: [r for r in sa.inspect(sa.create_engine(db_url)).get_columns(t)] for t in before}
    keep = {t: [c["name"] for c in cols if not (t == "assessments" and c["name"] in
                                                ("instructions", "questions_visible", "student_uploads_open",
                                                 "uploads_close_at"))
                and not (t == "submissions" and c["name"] == "submitted_by_user_id")]
            for t, cols in old_columns.items()}
    assert snapshot(db_url, keep) == before
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT instructions, questions_visible, student_uploads_open, uploads_close_at "
                                 "FROM assessments")).all()
        assert rows and all(tuple(r) == (None, False, False, None) for r in rows)
        assert c.execute(sa.text("SELECT COUNT(*) FROM submissions WHERE submitted_by_user_id IS NOT NULL")).scalar() == 0
        assert c.execute(sa.text("SELECT COUNT(*) FROM assessment_students")).scalar() == 0
    engine.dispose()


def test_0007_downgrade_restores_the_0006_data_and_schema_exactly(db_url):
    alembic("upgrade", "0006")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0007")
    alembic("downgrade", "0006")
    assert version(db_url) == "0006"
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0008: the maximum a review was given out of ----------
def test_0008_keeps_every_existing_value_and_guesses_no_maximum(db_url):
    alembic("upgrade", "0007")
    seed(db_url)
    before = snapshot(db_url)
    alembic("upgrade", "0008")
    assert version(db_url) == "0008"
    engine = sa.create_engine(db_url)
    keep = {t: [c["name"] for c in sa.inspect(engine).get_columns(t) if (t, c["name"]) != ("human_reviews", "max_marks")]
            for t in before}
    assert snapshot(db_url, keep) == before
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT max_marks FROM human_reviews")).all()
        assert rows and all(tuple(r) == (None,) for r in rows)
    engine.dispose()


def test_0008_downgrade_restores_the_0007_data_and_schema_exactly(db_url):
    alembic("upgrade", "0007")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0008")
    alembic("downgrade", "0007")
    assert version(db_url) == "0007"
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0009: notices, and the questions students are shown ----------
def _show(url: str, *, status: str) -> None:
    """The seeded assessments, visible and in `status`; the first gets two more approved questions and an unapproved one."""
    engine = sa.create_engine(url)
    with engine.begin() as c:
        c.execute(sa.text("UPDATE assessments SET questions_visible = :on, status = :s"), {"on": True, "s": status})
        c.execute(sa.text("UPDATE subquestions SET approved = :on"), {"on": True})
        qid = c.execute(sa.text("SELECT q.id FROM questions q JOIN assessments a ON a.id = q.assessment_id "
                                "ORDER BY a.created_at")).scalars().first()
        table = sa.table("subquestions", *(sa.column(n) for n in ("question_id", "key", "full_id", "text", "max_marks", "approved")),
                         sa.column("id", sa.Uuid()), sa.column("created_at", sa.DateTime(timezone=True)))
        for key, approved in (("a10", True), ("a9", True), ("z", False)):
            c.execute(table.insert().values(id=uuid.uuid4(), created_at=datetime.now(timezone.utc), question_id=qid, key=key,
                                            full_id=f"Q1{key}", text=f"Text {key} ✓", max_marks=2.5, approved=approved))
    engine.dispose()


def _shown(url: str) -> list:
    """Of every assessment, in the order they were created."""
    engine = sa.create_engine(url)
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT shown_questions FROM assessments ORDER BY created_at")).scalars().all()
    engine.dispose()
    return [json.loads(r) if isinstance(r, str) else r for r in rows]


@pytest.mark.parametrize("status, filled", [("MATERIALS_APPROVED", True), ("DRAFT", False)])
def test_0009_keeps_every_existing_value_and_what_students_see(db_url, status, filled):
    alembic("upgrade", "0008")
    seed(db_url)
    _show(db_url, status=status)
    before = snapshot(db_url)
    alembic("upgrade", "0009")
    assert version(db_url) == "0009"
    engine = sa.create_engine(db_url)
    keep = {t: [c["name"] for c in sa.inspect(engine).get_columns(t) if (t, c["name"]) != ("assessments", "shown_questions")]
            for t in before}
    assert snapshot(db_url, keep) == before
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT COUNT(*) FROM student_notices")).scalar() == 0
    engine.dispose()
    if not filled:
        assert _shown(db_url) == [None, None]  # their text may not be approved
        return
    shown, other = _shown(db_url)
    assert len(shown) == 3 and len(other) == 1  # each only its own
    ids = [q["id"] for q in shown]
    assert ids.index("Q1a9") < ids.index("Q1a10") and "Q1z" not in ids
    assert {"id": "Q1a10", "text": "Text a10 ✓", "max_marks": 2.5} in shown


def test_0009_fills_nothing_for_hidden_questions(db_url):
    alembic("upgrade", "0008")
    seed(db_url)
    _show(db_url, status="MATERIALS_APPROVED")
    engine = sa.create_engine(db_url)
    with engine.begin() as c:
        c.execute(sa.text("UPDATE assessments SET questions_visible = :off"), {"off": False})
    engine.dispose()
    alembic("upgrade", "0009")
    assert _shown(db_url) == [None, None]


def test_0009_downgrade_restores_the_0008_data_and_schema_exactly(db_url):
    alembic("upgrade", "0008")
    seed(db_url)
    _show(db_url, status="MATERIALS_APPROVED")
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0009")
    alembic("downgrade", "0008")
    assert version(db_url) == "0008"
    assert snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0009")  # and up again
    assert _shown(db_url)[0]


# ---------- 0010: interrupted uploads ----------
def test_0010_keeps_every_existing_value_and_interrupts_nothing(db_url, capsys):
    alembic("upgrade", "0009")
    seed(db_url)
    engine = sa.create_engine(db_url)
    with engine.begin() as c:
        c.execute(sa.text("UPDATE assessments SET student_uploads_open = :on"), {"on": True})
    before = snapshot(db_url)
    alembic("upgrade", "0010")
    assert version(db_url) == "0010" and "0010: 2 assessments" in capsys.readouterr().out
    new = {("assessments", "uploads_interrupted_at"), ("assessments", "interrupted_by_hiding")}
    keep = {t: [c["name"] for c in sa.inspect(engine).get_columns(t) if (t, c["name"]) not in new] for t in before}
    assert snapshot(db_url, keep) == before
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT uploads_interrupted_at, interrupted_by_hiding FROM assessments")).all()
    engine.dispose()
    assert rows and all((at, bool(hidden)) == (None, False) for at, hidden in rows)


def test_0010_downgrade_restores_the_0009_data_and_schema_exactly(db_url):
    alembic("upgrade", "0009")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0010")
    alembic("downgrade", "0009")
    assert version(db_url) == "0009"
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0011: what each sheet was uploaded for ----------
def test_0011_keeps_every_existing_value_and_guesses_no_task(db_url):
    alembic("upgrade", "0010")
    seed(db_url)
    before = snapshot(db_url)
    alembic("upgrade", "0011")
    assert version(db_url) == "0011"
    engine = sa.create_engine(db_url)
    keep = {t: [c["name"] for c in sa.inspect(engine).get_columns(t) if (t, c["name"]) != ("submissions", "task")]
            for t in before}
    assert snapshot(db_url, keep) == before
    with engine.connect() as c:
        rows = c.execute(sa.text("SELECT task FROM submissions")).all()
    engine.dispose()
    assert rows and all(tuple(r) == (None,) for r in rows)


def test_0011_downgrade_restores_the_0010_data_and_schema_exactly(db_url):
    alembic("upgrade", "0010")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0011")
    alembic("downgrade", "0010")
    assert version(db_url) == "0010"
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0012: replacement permissions ----------
def test_0012_adds_an_empty_table_and_the_downgrade_removes_only_it(db_url):
    alembic("upgrade", "0011")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0012")
    assert version(db_url) == "0012"
    after = snapshot(db_url)
    assert after.pop("replacement_permissions") == [] and after == before
    alembic("downgrade", "0011")
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0014: course plans ----------
COURSE_PLAN_TABLES = {"course_plans", "course_outcomes", "programme_outcomes", "outcome_mappings", "question_outcomes"}


def test_0014_adds_five_empty_tables_and_the_downgrade_removes_only_them(db_url):
    alembic("upgrade", "0013")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0014")
    assert version(db_url) == "0014"
    after = snapshot(db_url)
    assert {t for t in after if t not in before} == COURSE_PLAN_TABLES
    assert all(after.pop(t) == [] for t in COURSE_PLAN_TABLES) and after == before
    assert {t: s for t, s in schema(db_url).items() if t in shape} == shape
    alembic("downgrade", "0013")
    assert snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0014")
    assert version(db_url) == "0014"


# ---------- 0015: programmes, terms and the PO/PSO method ----------
TERM = {"academic_year", "semester", "term_key"}
NEW_IN_0015 = {"course_plans": TERM | {"programme_id", "po_method"}, "assessments": TERM}


def _run(url: str, *statements: str) -> None:
    engine = sa.create_engine(url)
    with engine.begin() as c:
        for statement in statements:
            c.execute(sa.text(statement))
    engine.dispose()


def test_0015_keeps_every_existing_value_and_sets_no_term_programme_or_method(db_url):
    alembic("upgrade", "0014")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0015")
    assert version(db_url) == "0015"
    after = schema(db_url)
    assert {t: {c[0] for c in s["columns"]} - {c[0] for c in shape[t]["columns"]} for t, s in after.items() if t in shape and s != shape[t]} == NEW_IN_0015
    keep = {t: [c[0] for c in s["columns"]] for t, s in shape.items()}
    assert snapshot(db_url, keep) == before  # outcomes, mappings and questions too: SQLite rebuilds the plans' table
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        for table, columns in NEW_IN_0015.items():
            rows = c.execute(sa.text(f"SELECT {', '.join(sorted(columns - {'term_key'}))}, term_key FROM {table}")).all()
            assert rows and all(tuple(r) == (None,) * (len(columns) - 1) + ("",) for r in rows)
        assert c.execute(sa.text("SELECT COUNT(*) FROM programmes")).scalar() == 0
        if engine.dialect.name == "sqlite":
            assert c.execute(sa.text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()


def test_0015_down_and_up_again_restores_the_0014_data_and_schema_exactly(db_url):
    alembic("upgrade", "0014")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0015")
    _run(db_url, "UPDATE course_plans SET academic_year = 'Y1', term_key = 'y1', po_method = 'weighted_mean'",
         "UPDATE assessments SET semester = 'S1', term_key = 's1'")
    alembic("downgrade", "0014")
    assert version(db_url) == "0014"
    assert snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0015")
    assert version(db_url) == "0015"


def test_0015_downgrade_refuses_two_plans_of_one_subject_and_changes_nothing(db_url):
    """0014 allows one plan for a subject. Which of two terms to drop is not the migration's to decide."""
    alembic("upgrade", "0014")
    seed(db_url)
    alembic("upgrade", "0015")
    engine = sa.create_engine(db_url)
    with engine.begin() as c:
        plan = sa.Table("course_plans", sa.MetaData(), autoload_with=c)  # as it is at 0015: the model has the columns of later revisions
        row = dict(c.execute(sa.select(plan)).mappings().first())
        new = uuid.uuid4()
        c.execute(plan.insert(), {**row, "id": new if engine.dialect.name == "postgresql" else new.hex, "academic_year": "Y2", "term_key": "y2"})
    engine.dispose()
    before, shape = snapshot(db_url), schema(db_url)
    with pytest.raises(RuntimeError, match="more than one course plan"):
        alembic("downgrade", "0014")
    assert version(db_url) == "0015" and snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0016: indexes ----------
def test_0016_only_adds_indexes_and_can_be_undone(db_url):
    alembic("upgrade", "0015")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0016")
    assert version(db_url) == "0016" and snapshot(db_url) == before
    after = schema(db_url)
    assert {t for t in after if after[t] != shape[t]} == {"audit_logs", "evidence", "criterion_scores"}
    assert all(after[t]["columns"] == shape[t]["columns"] for t in shape)
    alembic("downgrade", "0015")
    assert snapshot(db_url) == before and schema(db_url) == shape


# ---------- 0017: assessment weights and target levels ----------
NEW_IN_0017 = {"co_target_level", "po_target_level"}


def test_0017_keeps_every_existing_value_and_sets_no_weight_or_target(db_url):
    alembic("upgrade", "0016")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0017")
    assert version(db_url) == "0017"
    after = schema(db_url)
    assert set(after) - set(shape) == {"assessment_weights"} and {t for t in shape if after[t] != shape[t]} == {"course_plans"}
    assert {c[0] for c in after["course_plans"]["columns"]} - {c[0] for c in shape["course_plans"]["columns"]} == NEW_IN_0017
    assert snapshot(db_url, {t: [c[0] for c in s["columns"]] for t, s in shape.items()}) == before
    engine = sa.create_engine(db_url)
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT co_target_level, po_target_level FROM course_plans")).all() == [(None, None)] * 2
        assert c.execute(sa.text("SELECT COUNT(*) FROM assessment_weights")).scalar() == 0
    engine.dispose()


def test_0017_down_and_up_again_restores_the_0016_data_and_schema_exactly(db_url):
    alembic("upgrade", "0016")
    seed(db_url)
    before, shape = snapshot(db_url), schema(db_url)
    alembic("upgrade", "0017")
    _run(db_url, "UPDATE course_plans SET co_target_level = 2, po_target_level = 1.5",
         "INSERT INTO assessment_weights (id, plan_id, assessment_id, weight, created_at) "
         "SELECT p.id, p.id, (SELECT id FROM assessments LIMIT 1), 30, p.created_at FROM course_plans p")
    alembic("downgrade", "0016")
    assert version(db_url) == "0016" and snapshot(db_url) == before and schema(db_url) == shape
    alembic("upgrade", "0017")
    assert version(db_url) == "0017"
