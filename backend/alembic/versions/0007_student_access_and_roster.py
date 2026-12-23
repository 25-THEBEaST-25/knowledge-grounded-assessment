"""Students: assigned assessments, instructions, questions and their own uploads. Additive only.

- assessments.instructions (TEXT, NULL), questions_visible and student_uploads_open (BOOLEAN NOT NULL, default false)
  and uploads_close_at (NULL). Every existing assessment gets false/false/NULL: students see nothing new and cannot
  upload until an owner opens it.
- assessment_students: the roster. Owners add roll numbers; a student is assigned an assessment when on its roster
  (a student with a submission in it is also shown it, without a row being written).
- submissions.submitted_by_user_id (NULL, foreign key to users): the account that uploaded the sheet, for new rows.
  Existing rows keep NULL; nothing is guessed. Added as in 0005, without a table rebuild.

No existing value changes. The downgrade drops only what this revision added (and with it any roster rows and
settings made since)."""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assessments", sa.Column("instructions", sa.Text(), nullable=True))
    op.add_column("assessments", sa.Column("questions_visible", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("assessments", sa.Column("student_uploads_open", sa.Boolean(), nullable=False,
                                           server_default=sa.false()))
    op.add_column("assessments", sa.Column("uploads_close_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "assessment_students",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("added_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["added_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "student_id"),
    )
    op.create_index(op.f("ix_assessment_students_assessment_id"), "assessment_students", ["assessment_id"])
    op.create_index(op.f("ix_assessment_students_student_id"), "assessment_students", ["student_id"])

    bind = op.get_bind()
    uuid_type = sa.Uuid().compile(dialect=bind.dialect)
    constraint = "" if bind.dialect.name == "sqlite" else "CONSTRAINT fk_submissions_submitted_by_user_id "
    op.execute(f"ALTER TABLE submissions ADD COLUMN submitted_by_user_id {uuid_type} {constraint}REFERENCES users (id)")
    op.create_index(op.f("ix_submissions_submitted_by_user_id"), "submissions", ["submitted_by_user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_submissions_submitted_by_user_id"), table_name="submissions")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_submissions_submitted_by_user_id", "submissions", type_="foreignkey")
    op.drop_column("submissions", "submitted_by_user_id")
    op.drop_index(op.f("ix_assessment_students_student_id"), table_name="assessment_students")
    op.drop_index(op.f("ix_assessment_students_assessment_id"), table_name="assessment_students")
    op.drop_table("assessment_students")
    for column in ("uploads_close_at", "student_uploads_open", "questions_visible", "instructions"):
        op.drop_column("assessments", column)
