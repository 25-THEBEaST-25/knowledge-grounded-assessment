"""Individual accounts: password, sessions, invitations and assessment membership.

Additive only. It creates three tables, adds four columns to the empty-by-default users table and one unique index on
students.user_id. It writes no rows and changes no existing value: no existing assessment gets an owner and no
existing student gets an account (an admin assigns assessments, an invitation links a roll number).

No existing table is rebuilt, on SQLite either: every added column is nullable or has a default and carries no foreign
key, and the downgrade drops only what the upgrade added."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _refuse_shared_student_accounts() -> None:
    """The unique index would fail halfway through with a database error; say what is wrong before changing anything."""
    shared = op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM (SELECT user_id FROM students WHERE user_id IS NOT NULL "
        "GROUP BY user_id HAVING COUNT(*) > 1) AS shared")).scalar()
    if shared:
        raise RuntimeError(f"{shared} user account(s) are linked to more than one student. Each account may belong to "
                           "one roll number only: fix students.user_id by hand, then upgrade again. Nothing was changed.")


def upgrade() -> None:
    _refuse_shared_student_accounts()

    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_students_user_id"), "students", ["user_id"], unique=True)

    op.create_table(
        "sessions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_agent", sa.String(length=200), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)

    op.create_table(
        "invites",
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("roll_no", sa.String(length=50), nullable=True),
        sa.Column("assessment_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )

    op.create_table(
        "assessment_members",
        sa.Column("assessment_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("can_publish", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("added_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["added_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["assessment_id"], ["assessments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assessment_id", "user_id"),
    )
    op.create_index(op.f("ix_assessment_members_assessment_id"), "assessment_members", ["assessment_id"], unique=False)
    op.create_index(op.f("ix_assessment_members_user_id"), "assessment_members", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_assessment_members_user_id"), table_name="assessment_members")
    op.drop_index(op.f("ix_assessment_members_assessment_id"), table_name="assessment_members")
    op.drop_table("assessment_members")
    op.drop_table("invites")
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_table("sessions")
    op.drop_index(op.f("ix_students_user_id"), table_name="students")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "password_changed_at")
    op.drop_column("users", "is_active")
    op.drop_column("users", "password_hash")
