"""Reviews record the maximum they were given out of. Additive only.

- human_reviews.max_marks (FLOAT, NULL): the question's maximum marks when the review was made. A review counts only
  while the question still has that maximum. Existing reviews keep NULL: nothing is guessed. They count while their
  marks fit the question's maximum, and get the previous maximum recorded when it is changed.

No existing value changes. The previous program version runs on this schema. The downgrade drops only the column, and
with it the maximums recorded since."""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("human_reviews", sa.Column("max_marks", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("human_reviews", "max_marks")
