"""Permissions for a replacement answer sheet. Additive only: one new, empty table.

No existing row changes, and no existing pair of sheets is linked: whether one replaced the other was never recorded. The
previous program version runs on this schema. The foreign keys refuse to delete the student, assessment or sheet of a
permission. A downgrade drops the table: which sheet replaced which is then only in the audit log."""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "replacement_permissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), sa.ForeignKey("students.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), sa.ForeignKey("submissions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("new_submission_id", sa.Uuid(), sa.ForeignKey("submissions.id", ondelete="RESTRICT"), nullable=True, unique=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested", sa.Boolean(), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("interrupted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("interrupted_by_hiding", sa.Boolean(), nullable=False),
        sa.Column("permitted_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ("assessment_id", "student_id", "submission_id", "permitted_by"):
        op.create_index(op.f(f"ix_replacement_permissions_{column}"), "replacement_permissions", [column])


def downgrade() -> None:
    op.drop_table("replacement_permissions")
