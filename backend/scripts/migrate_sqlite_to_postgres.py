"""Copy all assessment data from a SQLite database into a freshly migrated, EMPTY PostgreSQL database.

This moves the rows only. It does NOT create the target schema, migrate Qdrant vectors, or move uploaded files on
disk -- those are separate (see docs/database.md and docs/DATABASE_RECOVERY.md). Run `alembic upgrade head` against
the PostgreSQL target first, then this tool, then point the application at PostgreSQL.

Safety, by construction:

- The SQLite source is only ever read. The tool issues no writes against it.
- The PostgreSQL target must already be at the head Alembic revision and have EVERY data table empty. If any table
  holds a row, the tool refuses and writes nothing -- so it can never overwrite or merge into a live database.
- Source and target must be at the same (head) schema revision, so the column set lines up exactly.
- All inserts run inside ONE target transaction. If anything fails -- a bad row, a constraint, or the final row-count
  check -- the transaction rolls back and the target is left empty. The source is untouched either way.
- `--dry-run` validates everything and reports the plan and row counts, but writes nothing. The write pass additionally
  requires `--yes`, so a copy never happens by accident.

Row integrity is checked twice: the SQLite source passes `PRAGMA integrity_check`, and after the copy (still inside the
transaction, before commit) every table's row count in PostgreSQL must equal the source's.

Usage (from the repository root):

    python -m backend.scripts.migrate_sqlite_to_postgres \
        --source  sqlite:////absolute/path/to/snaptix.db \
        --target  postgresql+psycopg://user:password@host:5432/dbname \
        --dry-run

    # then, once the dry run looks right:
    python -m backend.scripts.migrate_sqlite_to_postgres --source ... --target ... --yes
"""
import argparse
import sys

from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.engine import Engine, make_url

from backend.app.db.models import Base


class MigrationRefused(RuntimeError):
    """A safety precondition failed. Nothing was written."""


def _head_revision() -> str:
    """The single head revision of the bundled Alembic history."""
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[2]
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "backend" / "alembic"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if len(heads) != 1:
        raise MigrationRefused(f"expected exactly one Alembic head, found {heads}")
    return heads[0]


def _db_revision(engine: Engine) -> str | None:
    from alembic.migration import MigrationContext

    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _ordered_tables():
    """Data tables in insert order (parents before children). alembic_version is not here: Alembic owns it."""
    return list(Base.metadata.sorted_tables)


def _row_counts(engine: Engine) -> dict[str, int]:
    counts: dict[str, int] = {}
    with engine.connect() as conn:
        for table in _ordered_tables():
            counts[table.name] = conn.execute(select(func.count()).select_from(table)).scalar_one()
    return counts


def validate(source: Engine, target: Engine) -> dict[str, int]:
    """Check every precondition and return the source row counts. Raises MigrationRefused on any problem."""
    if source.dialect.name != "sqlite":
        raise MigrationRefused(f"--source must be a SQLite database, not {source.dialect.name}")
    if target.dialect.name != "postgresql":
        raise MigrationRefused(f"--target must be a PostgreSQL database, not {target.dialect.name}")

    with source.connect() as conn:
        result = conn.exec_driver_sql("PRAGMA integrity_check").scalar()
    if result != "ok":
        raise MigrationRefused(f"SQLite source failed its integrity check: {result}")

    head = _head_revision()
    src_rev, tgt_rev = _db_revision(source), _db_revision(target)
    if src_rev != head:
        raise MigrationRefused(f"source is at revision {src_rev!r}, not head {head!r}. Upgrade or dump a matching copy.")
    if tgt_rev != head:
        raise MigrationRefused(f"target is at revision {tgt_rev!r}, not head {head!r}. Run `alembic upgrade head` on it first.")

    # The target must already have the schema (checked above) and must be empty of data.
    missing = [t.name for t in _ordered_tables() if not inspect(target).has_table(t.name)]
    if missing:
        raise MigrationRefused(f"target is missing tables: {missing}. Run `alembic upgrade head` on it first.")
    target_counts = _row_counts(target)
    non_empty = {name: n for name, n in target_counts.items() if n}
    if non_empty:
        raise MigrationRefused(
            "target is not empty, so it may be a live database -- refusing to touch it. Rows found in: "
            + ", ".join(f"{name}={n}" for name, n in non_empty.items()))

    return _row_counts(source)


def copy(source: Engine, target: Engine, source_counts: dict[str, int], batch_size: int) -> None:
    """Copy every row, parents first, in one target transaction. Verifies counts before committing."""
    with source.connect() as sconn, target.begin() as tconn:
        for table in _ordered_tables():
            if not source_counts[table.name]:
                continue
            result = sconn.execution_options(stream_results=True).execute(select(table))
            while rows := result.fetchmany(batch_size):
                tconn.execute(table.insert(), [dict(r._mapping) for r in rows])
        # Still inside the transaction: if a count is wrong, this raises and the whole copy rolls back.
        for table in _ordered_tables():
            got = tconn.execute(select(func.count()).select_from(table)).scalar_one()
            if got != source_counts[table.name]:
                raise MigrationRefused(
                    f"copied {got} rows into {table.name} but the source has {source_counts[table.name]}; rolled back")


def run(source_url: str, target_url: str, *, write: bool, batch_size: int, out=sys.stdout) -> int:
    source = create_engine(source_url)
    target = create_engine(target_url, pool_pre_ping=True)
    try:
        source_counts = validate(source, target)
        total = sum(source_counts.values())
        populated = {name: n for name, n in source_counts.items() if n}
        safe_target = make_url(target_url).render_as_string(hide_password=True)
        print(f"Source: {make_url(source_url).render_as_string(hide_password=True)}", file=out)
        print(f"Target: {safe_target}  (at head revision, empty -- OK to fill)", file=out)
        print(f"Plan: copy {total} rows across {len(populated)} non-empty tables:", file=out)
        for name, n in populated.items():
            print(f"  {name}: {n}", file=out)
        if not write:
            print("\nDry run: nothing was written. Re-run with --yes to copy.", file=out)
            return 0
        copy(source, target, source_counts, batch_size)
        print(f"\nCopied {total} rows. Target row counts match the source.", file=out)
        return 0
    except MigrationRefused as exc:
        print(f"Refused: {exc}", file=out)
        return 2
    finally:
        source.dispose()
        target.dispose()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Copy SQLite assessment data into an empty PostgreSQL database.")
    ap.add_argument("--source", required=True, help="SQLite URL, e.g. sqlite:////abs/path/snaptix.db")
    ap.add_argument("--target", required=True, help="PostgreSQL URL, e.g. postgresql+psycopg://user:pw@host:5432/db")
    ap.add_argument("--yes", action="store_true", help="actually copy (without it, the run is a dry run)")
    ap.add_argument("--dry-run", action="store_true", help="validate and report only; never writes (the default)")
    ap.add_argument("--batch-size", type=int, default=1000, help="rows per insert (default 1000)")
    args = ap.parse_args(argv)
    write = args.yes and not args.dry_run
    return run(args.source, args.target, write=write, batch_size=args.batch_size)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
