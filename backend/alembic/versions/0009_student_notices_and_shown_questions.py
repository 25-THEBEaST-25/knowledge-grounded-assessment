"""Notices to students, and the questions they are shown. Additive only.

- student_notices: one row for each student and event (questions hidden, removed from the roster). Rows are only ever
  added. An assessment or student with a notice cannot be deleted (RESTRICT).
- assessments.shown_questions (JSON, NULL): the questions students see: id, text and maximum marks. Until now the page
  worked this out from the approval, so every edit of a model answer made shown questions disappear.

shown_questions is filled for assessments whose questions students see right now, so nobody loses sight of them. One
that is visible but waits for approval stays empty, because its text may not be approved: its students saw no questions
before the upgrade either, and see them again after the next approval. The upgrade prints how many there are. No other
existing value changes. The previous program version runs on this schema. The downgrade drops the notices."""
import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

JSON = sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")


def _natural(full_id: str) -> list:  # as the page orders them: Q2 before Q10
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", full_id)]


def upgrade() -> None:
    op.create_table(
        "student_notices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("student_id", sa.Uuid(), sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", JSON, nullable=False),
    )
    op.create_index("ix_student_notices_student_id", "student_notices", ["student_id"])
    op.create_index("ix_student_notices_assessment_id", "student_notices", ["assessment_id"])
    op.add_column("assessments", sa.Column("shown_questions", JSON, nullable=True))

    if op.get_context().as_sql:  # `alembic upgrade --sql` has no rows to read
        return
    a = sa.table("assessments", sa.column("id", sa.Uuid()), sa.column("status", sa.String()),
                 sa.column("questions_visible", sa.Boolean()), sa.column("shown_questions", JSON))
    q = sa.table("questions", sa.column("id", sa.Uuid()), sa.column("assessment_id", sa.Uuid()))
    s = sa.table("subquestions", sa.column("question_id", sa.Uuid()), sa.column("full_id", sa.String()),
                 sa.column("text", sa.Text()), sa.column("max_marks", sa.Float()), sa.column("approved", sa.Boolean()))
    db, waiting = op.get_bind(), 0
    for aid, status in db.execute(sa.select(a.c.id, a.c.status).where(a.c.questions_visible.is_(True))).all():
        if status != "MATERIALS_APPROVED":
            waiting += 1
            continue
        rows = db.execute(sa.select(s.c.full_id, s.c.text, s.c.max_marks).select_from(s.join(q, s.c.question_id == q.c.id))
                          .where(q.c.assessment_id == aid, s.c.approved.is_(True))).all()
        shown = [{"id": full_id, "text": text, "max_marks": marks} for full_id, text, marks in sorted(rows, key=lambda r: _natural(r[0]))]
        db.execute(a.update().where(a.c.id == aid).values(shown_questions=shown))
    if waiting:
        print(f"0009: {waiting} assessments show their questions but wait for approval. Their students see the "
              "questions again after the next approval.")


def downgrade() -> None:
    op.drop_column("assessments", "shown_questions")
    op.drop_table("student_notices")
