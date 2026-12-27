"""The questions and instructions each answer sheet was uploaded for. Additive only.

- submissions.task (JSON, NULL): recorded with every new sheet and never changed. Existing sheets keep NULL, which the
  review page shows as "Not recorded": what applied when they were uploaded is not guessed.

No existing value changes. The previous program version runs on this schema. The downgrade drops only the column, and with
it the records made since."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("submissions", sa.Column(
        "task", sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql"), nullable=True))


def downgrade() -> None:
    op.drop_column("submissions", "task")
