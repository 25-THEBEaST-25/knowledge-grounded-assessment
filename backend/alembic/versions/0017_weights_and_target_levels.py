"""Assessment weights and target levels of course plans. Additive: no existing value changes.

- assessment_weights: how much an assessment counts in a plan's CO levels; empty, so every plan calculates as before.
- course_plans.co_target_level and po_target_level: the level COs, and POs and PSOs, should reach; NULL, so nothing is judged.

The two columns bring their CHECK with them, which SQLite and PostgreSQL both accept, so course_plans is not rebuilt. The
previous program version runs on this schema; it does not read weights, so it would show a weighted plan's levels as if it
had none. The downgrade drops the weights and targets entered since, and nothing else."""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

TARGETS = ("co_target_level", "po_target_level")


def upgrade() -> None:
    op.create_table(
        "assessment_weights",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("course_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", sa.Uuid(), sa.ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_id", "assessment_id"),
        sa.CheckConstraint("weight > 0 AND weight <= 100", name="ck_assessment_weights_weight"),
    )
    op.create_index(op.f("ix_assessment_weights_assessment_id"), "assessment_weights", ["assessment_id"])
    for column in TARGETS:  # by hand: Alembic does not add a column with a CHECK on SQLite
        op.execute(f"ALTER TABLE course_plans ADD COLUMN {column} FLOAT\n"
                   f"CONSTRAINT ck_course_plans_{column} CHECK ({column} > 0 AND {column} <= 3)")


def downgrade() -> None:
    for column in reversed(TARGETS):
        op.drop_column("course_plans", column)  # and its CHECK with it
    op.drop_table("assessment_weights")
