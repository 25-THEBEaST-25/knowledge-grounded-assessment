# Recovering the database

What to do when data is lost, damaged or wrong. Details of the tools: [deployment.md](deployment.md#backups).

**Three rules.** Stop SNAPTIX first. Restore to a **new** place, never over the live one. Keep the damaged database until everything is settled.

## Which case is it?

| What happened | What to do |
| --- | --- |
| The API does not start: "schema is not current" | Nothing is lost. Back up, then `alembic -c backend/alembic.ini upgrade head` |
| The computer or the server went off during work | Start again. Finished answers are kept; an interrupted evaluation is released and can be started again |
| An upload stopped half-way | Nothing was recorded; upload again. A file without a record can stay in the storage folder and harms nothing |
| A mark is wrong | Do **not** restore. Unpublish, correct, publish: the history stays |
| A file is missing or a page answers 500 | `scripts/check.sh health`, then the log, then a restore if data is gone |
| The database is damaged or deleted | [Restore](#restore) |
| An upgrade went wrong | [Restore](#restore) the backup made before it, and run the earlier version on it. **Never downgrade the schema with real data**: it deletes what newer tables hold |
| The search index (Qdrant) is lost | Approve each assessment again. It holds nothing that is not in the database |

## Before anything happens

```bash
scripts/backup.sh --keep 14          # backs up database and files, then restores them in a scratch place and compares
scripts/check.sh backup              # is the newest backup recent, and are its files unchanged?
```

Run the first every day by a schedule ([example](deployment.md#backups)), and copy the folders off the computer, encrypted. PostgreSQL also needs an
empty scratch database in `RESTORE_CHECK_DATABASE_URL` for the comparison.

## Restore

```bash
scripts/stop.sh
scripts/backup.sh verify ~/snaptix-backups/<time>            # must pass; if not, take the backup before it
mkdir -p ~/snaptix-restored
cp ~/snaptix-backups/<time>/database.sqlite3 ~/snaptix-restored/snaptix.db
tar -xzf ~/snaptix-backups/<time>/storage.tar.gz -C ~/snaptix-restored
```

PostgreSQL: `createdb` a new database and `pg_restore` into it ([commands](deployment.md#restoring)).

Then set `DATABASE_URL` and `STORAGE_DIR` to the new places, start SNAPTIX and look at: `scripts/check.sh health`; one sign-in; one assessment; one original
answer sheet; one published result; one attainment page. Only then is it the live one.

**What was entered after the backup is not in it.** Compare the audit log of the damaged database, if it can still be read, and decide with the faculty
members how to enter it again.

## How often this was tried

| Trial | Result |
| --- | --- |
| Drill on 31 December 2026, SQLite: a copy of the recorded demonstration (331 rows, 17 files) was backed up, verified, restored to a new place and started beside the original | Both answered the same for the assessments, the PO attainment, the student's results and every original sheet, byte for byte. Backup, check and start took seconds |
| The same drill: one byte of the backup changed | Refused: "does not match its checksum" |
| PostgreSQL: `pg_dump`, restore into an empty database and comparison of every table (`test_backup`, in CI) | passed |
| Going up, down and up through all migrations on PostgreSQL (CI job `migrations`) | passed, on an empty database |
| Older databases with data in them brought up to date (`test_data_before_upgrade`, `test_migrations`) | passed |
| The process killed with `SIGKILL` during an evaluation (`test_evaluation_graph`) | finished answers kept, the rest started again |

Not tried: a restore on a public server, a large database, a damaged disk.
