"""The account behind each new audit row and review.

- audit_logs.actor_user_id, human_reviews.reviewer_user_id: nullable, indexed, with a foreign key to users.id. The
  default ON DELETE NO ACTION refuses to delete an account any row points at, as RESTRICT would; it is used because
  SQLAlchemy cannot read an inline ON DELETE clause back from SQLite, and the schema check compares exactly. Existing rows keep NULL and their name text unchanged: the name is a snapshot of who acted
  then, and no existing row is matched to an account, because a name is no proof of identity.

The foreign key is added with ALTER TABLE ... ADD COLUMN ... REFERENCES, which both PostgreSQL and SQLite accept for a
nullable column without rebuilding the table (Alembic's add_column would need a batch rebuild on SQLite). Every value
is NULL, so there is nothing for the constraint to check. The downgrade drops only the two columns and their indexes."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

COLUMNS = (("audit_logs", "actor_user_id"), ("human_reviews", "reviewer_user_id"))


def upgrade() -> None:
    bind = op.get_bind()
    uuid_type = sa.Uuid().compile(dialect=bind.dialect)  # UUID on PostgreSQL, CHAR(32) on SQLite
    for table, column in COLUMNS:
        constraint = "" if bind.dialect.name == "sqlite" else f"CONSTRAINT fk_{table}_{column} "
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column} {uuid_type} "
                   f"{constraint}REFERENCES users (id)")
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column], unique=False)


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
        if op.get_bind().dialect.name != "sqlite":
            op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
        op.drop_column(table, column)
