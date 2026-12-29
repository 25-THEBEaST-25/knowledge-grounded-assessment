"""Indexes for what grows with every action. No table, column or value changes.

- audit_logs (entity_id, created_at): the history of one answer or question was a search through the whole log, on every
  review page and every publication.
- evidence.criterion_id, criterion_scores.criterion_id: removing or replacing a rubric criterion searches both tables for
  rows that refer to it.

PostgreSQL blocks writes to a table while it builds an index on it: apply this as every migration, with the server stopped."""
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

INDEXES = (("ix_audit_logs_entity_id_created_at", "audit_logs", ["entity_id", "created_at"]),
           ("ix_evidence_criterion_id", "evidence", ["criterion_id"]),
           ("ix_criterion_scores_criterion_id", "criterion_scores", ["criterion_id"]))


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
