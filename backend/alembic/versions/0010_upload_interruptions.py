"""When student uploads were interrupted, so that the time can be given back. Additive only.

- assessments.uploads_interrupted_at (TIMESTAMPTZ, NULL): since when open uploads do not work; NULL while they do.
- assessments.interrupted_by_hiding (BOOLEAN, false): the interruption also waits for hidden questions to be shown again.

Nothing is filled: for an assessment that waits for approval during the upgrade, nobody recorded when its uploads stopped.
The upgrade prints how many of those have uploads switched on; their owners set the deadline themselves. No existing value
changes. The previous program version runs on this schema. The downgrade drops only the two columns."""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assessments", sa.Column("uploads_interrupted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assessments", sa.Column("interrupted_by_hiding", sa.Boolean(), nullable=False, server_default=sa.false()))
    if op.get_context().as_sql:  # `alembic upgrade --sql` has no rows to read
        return
    a = sa.table("assessments", sa.column("status", sa.String()), sa.column("student_uploads_open", sa.Boolean()))
    waiting = op.get_bind().execute(sa.select(sa.func.count()).select_from(a).where(
        a.c.student_uploads_open.is_(True), a.c.status != "MATERIALS_APPROVED")).scalar()
    if waiting:
        print(f"0010: {waiting} assessments have student uploads switched on but wait for approval. Since when is not known, "
              "so their deadlines do not move by themselves: their owners must check them.")


def downgrade() -> None:
    op.drop_column("assessments", "interrupted_by_hiding")
    op.drop_column("assessments", "uploads_interrupted_at")
