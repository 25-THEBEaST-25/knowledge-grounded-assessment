"""Case-insensitive roll numbers, email-bound invitations and admin-issued password resets.

- students.roll_key: the roll number without regard to case, width or surrounding spaces, unique. Filled from roll_no
  for every existing student; roll_no itself, the value people see, is not changed. Stops before any change if two
  existing roll numbers differ only in case or spacing: merging them would be a guess about identity.
- invites.email: an invitation may be limited to one address.
- password_resets: a new, empty table.

Additive and without table rebuilds on SQLite: the new columns carry no foreign key. The downgrade drops only what the
upgrade added."""
import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _key(roll_no: str) -> str:
    # Kept here, not imported, so this migration means the same thing whatever the application code becomes.
    return unicodedata.normalize("NFKC", roll_no).strip().casefold()


def upgrade() -> None:
    conn = op.get_bind()
    students = sa.table("students", sa.column("id", sa.Uuid()), sa.column("roll_no", sa.String()),
                        sa.column("roll_key", sa.String()))
    rows = conn.execute(sa.select(students.c.id, students.c.roll_no)).all()
    keys: dict = {}
    for _id, roll_no in rows:
        keys.setdefault(_key(roll_no), []).append(_id)
    clashes = sum(1 for ids in keys.values() if len(ids) > 1)
    if clashes:
        raise RuntimeError(
            f"{clashes} roll number(s) exist more than once, differing only in case or spacing (for example R001 and "
            "r001). They may be one student or two; this migration does not guess. Find them with: SELECT roll_no FROM "
            "students ORDER BY lower(trim(roll_no)); rename or merge them by hand, then upgrade again. Nothing was "
            "changed.")

    op.add_column("students", sa.Column("roll_key", sa.String(length=100), nullable=True))
    for _id, roll_no in rows:
        conn.execute(students.update().where(students.c.id == _id).values(roll_key=_key(roll_no)))
    op.create_index(op.f("ix_students_roll_key"), "students", ["roll_key"], unique=True)

    op.add_column("invites", sa.Column("email", sa.String(length=320), nullable=True))

    op.create_table(
        "password_resets",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )
    op.create_index(op.f("ix_password_resets_user_id"), "password_resets", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_password_resets_user_id"), table_name="password_resets")
    op.drop_table("password_resets")
    op.drop_column("invites", "email")
    op.drop_index(op.f("ix_students_roll_key"), table_name="students")
    op.drop_column("students", "roll_key")
