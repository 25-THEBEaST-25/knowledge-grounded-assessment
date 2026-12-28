"""Programmes, terms and the PO/PSO method. Additive: no existing value changes.

- programmes: a degree programme as one faculty member entered it; empty.
- course_plans and assessments: academic_year and semester (NULL) with term_key ('' for no term), the two in the form they
  are compared in. Every existing plan and assessment has no term, so each plan covers what it covered before.
- course_plans.programme_id (NULL, a programme of the same owner) and po_method (NULL: no PO or PSO figure is calculated
  until faculty choose how).
- A faculty member can have a plan for each term of a subject: the unique constraint gets term_key, which is never NULL.

SQLite cannot change a table's constraints, so there course_plans is rebuilt (copy, drop, rename) in the migration's
transaction; its outcomes and mappings refer to it by name and stay. PostgreSQL alters it in place. The previous program
version runs on this schema. The downgrade drops only what this revision added, and with it the programmes, terms and
methods entered since. It refuses, changing nothing, while somebody has two plans for one subject."""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

KEPT = ("id", "subject_id", "owner_user_id", "target_percent", "level1_percent", "level2_percent", "level3_percent", "created_at")
OLD_UNIQUE, NEW_UNIQUE = "course_plans_subject_id_owner_user_id_key", "course_plans_subject_id_owner_user_id_term_key_key"
OWN_PROGRAMME = "course_plans_programme_id_owner_user_id_fkey"
METHOD = "po_method IN ('weighted_mean', 'scaled_strength')"
RULE = ("(target_percent IS NULL AND level1_percent IS NULL AND level2_percent IS NULL AND level3_percent IS NULL) OR "
        "(target_percent IS NOT NULL AND level1_percent IS NOT NULL AND level2_percent IS NOT NULL "
        "AND level3_percent IS NOT NULL AND target_percent > 0 AND target_percent <= 100 AND level1_percent > 0 "
        "AND level1_percent < level2_percent AND level2_percent < level3_percent AND level3_percent <= 100)")


def _term() -> list:
    return [sa.Column("academic_year", sa.String(30), nullable=True), sa.Column("semester", sa.String(30), nullable=True),
            sa.Column("term_key", sa.String(200), nullable=False, server_default="")]


def _of_plans() -> list:
    return [*_term(), sa.Column("programme_id", sa.Uuid(), nullable=True), sa.Column("po_method", sa.String(30), nullable=True)]


def _rebuild_plans(*added) -> None:
    """SQLite only. `added`: what the new table has beside the columns and constraints of 0014 that stay."""
    op.create_table(
        "course_plans_new",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subject_id", sa.Uuid(), sa.ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        *(sa.Column(c, sa.Float(), nullable=True) for c in KEPT[3:7]),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(RULE, name="ck_course_plans_rule"), *added)
    op.execute(f"INSERT INTO course_plans_new ({', '.join(KEPT)}) SELECT {', '.join(KEPT)} FROM course_plans")
    op.drop_table("course_plans")
    op.rename_table("course_plans_new", "course_plans")
    op.create_index(op.f("ix_course_plans_owner_user_id"), "course_plans", ["owner_user_id"])


def upgrade() -> None:
    op.create_table(
        "programmes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("institution", sa.String(200), nullable=False),
        sa.Column("department", sa.String(200), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("match_key", sa.String(640), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_user_id", "match_key"),
        sa.UniqueConstraint("id", "owner_user_id"),
    )
    for column in _term():
        op.add_column("assessments", column)
    if op.get_bind().dialect.name == "sqlite":
        _rebuild_plans(
            *_of_plans(), sa.UniqueConstraint("subject_id", "owner_user_id", "term_key"),
            sa.CheckConstraint(METHOD, name="ck_course_plans_po_method"),
            sa.ForeignKeyConstraint(["programme_id", "owner_user_id"], ["programmes.id", "programmes.owner_user_id"], ondelete="RESTRICT"))
    else:
        for column in _of_plans():
            op.add_column("course_plans", column)
        op.drop_constraint(OLD_UNIQUE, "course_plans", type_="unique")
        op.create_unique_constraint(NEW_UNIQUE, "course_plans", ["subject_id", "owner_user_id", "term_key"])
        op.create_check_constraint("ck_course_plans_po_method", "course_plans", METHOD)
        op.create_foreign_key(OWN_PROGRAMME, "course_plans", "programmes", ["programme_id", "owner_user_id"], ["id", "owner_user_id"],
                              ondelete="RESTRICT")
    op.create_index(op.f("ix_course_plans_programme_id"), "course_plans", ["programme_id"])


def downgrade() -> None:
    bind = op.get_bind()
    several = bind.execute(sa.text("SELECT COUNT(*) FROM (SELECT 1 AS one FROM course_plans GROUP BY subject_id, owner_user_id "
                                   "HAVING COUNT(*) > 1) AS several")).scalar()
    if several:
        raise RuntimeError(f"{several} time(s), a faculty member has more than one course plan for a subject (one for each term). The "
                           "earlier version allows one: delete the others in SNAPTIX first. Nothing was changed.")
    op.drop_index(op.f("ix_course_plans_programme_id"), table_name="course_plans")
    if bind.dialect.name == "sqlite":
        _rebuild_plans(sa.UniqueConstraint("subject_id", "owner_user_id"))
    else:
        op.drop_constraint(OWN_PROGRAMME, "course_plans", type_="foreignkey")
        op.drop_constraint("ck_course_plans_po_method", "course_plans", type_="check")
        op.drop_constraint(NEW_UNIQUE, "course_plans", type_="unique")
        for column in reversed(_of_plans()):
            op.drop_column("course_plans", column.name)
        op.create_unique_constraint(OLD_UNIQUE, "course_plans", ["subject_id", "owner_user_id"])
    for column in reversed(_term()):
        op.drop_column("assessments", column.name)
    op.drop_table("programmes")
