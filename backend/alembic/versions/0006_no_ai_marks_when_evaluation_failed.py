"""No AI marks when the AI evaluation failed.

- human_reviews.ai_marks and assessment_results.ai_total become nullable. NULL means "the AI proposed no marks" (its
  evaluation failed or never ran), which until now could only be stored as 0, the same as a real proposal of 0.
- Only the NOT NULL constraints are relaxed. No value is changed: existing rows keep their numbers.
- SQLite cannot alter a column's nullability, so there both tables are rebuilt by Alembic's batch mode (copy, drop,
  rename) in the migration's transaction; PostgreSQL alters the columns in place.
- The downgrade restores NOT NULL, and refuses (changing nothing) while any row holds NULL, rather than turning a
  missing AI proposal into 0 marks."""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

COLUMNS = (("human_reviews", "ai_marks"), ("assessment_results", "ai_total"))


def upgrade() -> None:
    for table, column in COLUMNS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=sa.Float(), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    for table, column in COLUMNS:
        nulls = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NULL")).scalar()
        if nulls:
            raise RuntimeError(f"{nulls} row(s) of {table} have no {column} (an AI evaluation failed); a downgrade "
                               "would have to invent 0 marks for them. Nothing was changed.")
    for table, column in COLUMNS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(column, existing_type=sa.Float(), nullable=False)
