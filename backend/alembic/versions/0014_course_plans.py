"""Course plans: a faculty member's outcomes, mappings and attainment rule for one subject. Additive only: five new,
empty tables.

No existing row changes, and no outcome, mapping or cut-off is suggested. The previous program version runs on this
schema. Attainment is calculated when asked for and stored nowhere. A downgrade drops the five tables, and with them
everything faculty entered in a plan."""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

# The other foreign keys come first in a unique constraint, which already serves lookups by them.
INDEXES = (("course_plans", "owner_user_id"), ("outcome_mappings", "programme_outcome_id"),
           ("question_outcomes", "plan_id"), ("question_outcomes", "course_outcome_id"))


def upgrade() -> None:
    op.create_table(
        "course_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subject_id", sa.Uuid(), sa.ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_percent", sa.Float(), nullable=True),
        sa.Column("level1_percent", sa.Float(), nullable=True),
        sa.Column("level2_percent", sa.Float(), nullable=True),
        sa.Column("level3_percent", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("subject_id", "owner_user_id"),
        sa.CheckConstraint(
            "(target_percent IS NULL AND level1_percent IS NULL AND level2_percent IS NULL AND level3_percent IS NULL) OR "
            "(target_percent IS NOT NULL AND level1_percent IS NOT NULL AND level2_percent IS NOT NULL "
            "AND level3_percent IS NOT NULL AND target_percent > 0 AND target_percent <= 100 AND level1_percent > 0 "
            "AND level1_percent < level2_percent AND level2_percent < level3_percent AND level3_percent <= 100)",
            name="ck_course_plans_rule"),
    )
    op.create_table(
        "course_outcomes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("course_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("code_key", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_id", "code_key"),
        sa.UniqueConstraint("id", "plan_id"),
    )
    op.create_table(
        "programme_outcomes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("course_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("code_key", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_id", "code_key"),
        sa.CheckConstraint("kind IN ('PO', 'PSO')", name="ck_programme_outcomes_kind"),
    )
    op.create_table(
        "outcome_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("course_outcome_id", sa.Uuid(), sa.ForeignKey("course_outcomes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("programme_outcome_id", sa.Uuid(), sa.ForeignKey("programme_outcomes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("strength", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("course_outcome_id", "programme_outcome_id"),
        sa.CheckConstraint("strength IN (1, 2, 3)", name="ck_outcome_mappings_strength"),
    )
    op.create_table(
        "question_outcomes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subquestion_id", sa.Uuid(), sa.ForeignKey("subquestions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("course_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("course_outcome_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("subquestion_id", "plan_id"),
        sa.ForeignKeyConstraint(["course_outcome_id", "plan_id"], ["course_outcomes.id", "course_outcomes.plan_id"],
                                ondelete="CASCADE"),
    )
    for table, column in INDEXES:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def downgrade() -> None:
    for table in ("question_outcomes", "outcome_mappings", "programme_outcomes", "course_outcomes", "course_plans"):
        op.drop_table(table)
