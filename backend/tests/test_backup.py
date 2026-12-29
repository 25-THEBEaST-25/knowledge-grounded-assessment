"""scripts/backup: a backup can be restored to exactly what it recorded, a damaged one is detected, and neither the
live database nor STORAGE_DIR is changed. SQLite always; PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set and the
PostgreSQL client tools (pg_dump, pg_restore) are installed."""
import json
import sqlite3
import stat
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa

from backend.scripts import backup
from backend.tests.account_helpers import PG_URL
from backend.tests.test_migrations import COURSE_PLAN_TABLES, alembic, seed


def _tree_digest(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture()
def live(tmp_path, monkeypatch):
    """A migrated SQLite database with made-up rows, and a storage folder with two files."""
    db = tmp_path / "live.db"
    url = f"sqlite:///{db}"
    monkeypatch.setenv("DATABASE_URL", url)
    alembic("upgrade", "head")
    seed(url)
    storage = tmp_path / "storage"
    (storage / "submissions" / "a1").mkdir(parents=True)
    (storage / "submissions" / "a1" / "sheet.png").write_bytes(b"\x89PNG made-up sheet")
    (storage / "materials.txt").write_text("made-up material ✓")
    monkeypatch.setenv("STORAGE_DIR", str(storage))
    monkeypatch.setattr(backup, "load_project_env", lambda: None)  # never the developer's .env
    return {"db": db, "storage": storage, "dest": tmp_path / "backups"}


def test_a_backup_restores_to_exactly_what_it_recorded_and_changes_nothing_live(live):
    before_db, before_files = live["db"].read_bytes(), _tree_digest(live["storage"])
    target = backup.create(live["dest"])
    assert backup.verify(target) == []
    m = json.loads((target / "manifest.json").read_text())
    assert m["database"] == "sqlite" and m["revision"] == "0017"
    assert all(m["tables"][t]["rows"] == 2 for t in COURSE_PLAN_TABLES)
    assert m["tables"]["users"]["rows"] == 2 and m["storage"]["count"] == 2
    con = sqlite3.connect(live["db"])
    hashes = [h for (h,) in con.execute("SELECT password_hash FROM users WHERE password_hash IS NOT NULL")]
    con.close()
    assert hashes and not any(h in json.dumps(m) for h in hashes)  # row values never: only counts and fingerprints
    assert live["db"].read_bytes() == before_db and _tree_digest(live["storage"]) == before_files
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in target.iterdir())


def test_the_backup_is_independent_of_later_changes(live):
    target = backup.create(live["dest"])
    con = sqlite3.connect(live["db"])
    con.execute("DELETE FROM audit_logs")
    con.commit()
    con.close()
    (live["storage"] / "materials.txt").unlink()
    assert backup.verify(target) == []


def test_a_damaged_archive_or_database_copy_is_detected(live):
    target = backup.create(live["dest"])
    archive = target / "storage.tar.gz"
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0xFF
    archive.write_bytes(bytes(data))
    assert any("storage.tar.gz does not match its checksum" in p for p in backup.verify(target))

    target2 = backup.create(live["dest"], now=datetime.now(timezone.utc) + timedelta(seconds=5))
    db_copy = target2 / "database.sqlite3"
    con = sqlite3.connect(db_copy)
    con.execute("DELETE FROM audit_logs")
    con.commit()
    con.close()
    m = json.loads((target2 / "manifest.json").read_text())
    m["checksums"]["database.sqlite3"] = backup._sha256_file(db_copy)  # someone updated the checksum too
    (target2 / "manifest.json").write_text(json.dumps(m))
    problems = backup.verify(target2)
    assert any(p.startswith("table audit_logs") for p in problems), problems


def test_keep_deletes_only_older_backups_made_by_the_tool(live):
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    made = [backup.create(live["dest"], now=t0 + timedelta(minutes=i)) for i in range(3)]
    other = live["dest"] / "my-notes"
    other.mkdir()
    newest = backup.create(live["dest"], keep=2, now=t0 + timedelta(minutes=3))
    assert sorted(p.name for p in live["dest"].iterdir()) == sorted([made[2].name, newest.name, "my-notes"])
    with pytest.raises(backup.BackupError):
        backup.prune(live["dest"], 0)


def test_a_failed_backup_leaves_nothing_that_looks_complete(live, monkeypatch):
    monkeypatch.setattr(backup, "fingerprint", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        backup.create(live["dest"])
    assert backup.backups(live["dest"]) == [] and list(live["dest"].iterdir()) == []


def test_the_command_line_reports_without_secrets(live, capsys):
    assert backup.main(["create", "--dest", str(live["dest"])]) == 0
    out = capsys.readouterr().out
    assert "revision 0017" in out and "Backup written" in out
    target = backup.backups(live["dest"])[0]
    assert backup.main(["verify", str(target)]) == 0
    assert "Restore check passed" in capsys.readouterr().out
    (target / "storage.tar.gz").write_bytes(b"broken")
    assert backup.main(["verify", str(target)]) == 1


def test_redacted_urls_hide_the_password():
    assert "s3cret" not in backup.redacted("postgresql+psycopg://snaptix:s3cret@db:5432/snaptix")


# With a PostgreSQL URL this must run: missing or mismatched client tools fail it (pg_tool raises), never skip it.
@pytest.mark.skipif(not PG_URL, reason="needs SNAPTIX_TEST_POSTGRES_URL")
def test_postgresql_backup_and_restore_check(tmp_path, monkeypatch):
    admin = sa.create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    live_db, scratch_db = f"b_{uuid.uuid4().hex[:10]}", f"r_{uuid.uuid4().hex[:10]}"
    with admin.connect() as c:
        c.execute(sa.text(f'CREATE DATABASE "{live_db}"'))
        c.execute(sa.text(f'CREATE DATABASE "{scratch_db}"'))
    base = sa.engine.make_url(PG_URL)
    live_url = base.set(database=live_db).render_as_string(hide_password=False)
    scratch_url = base.set(database=scratch_db).render_as_string(hide_password=False)
    try:
        monkeypatch.setenv("DATABASE_URL", live_url)
        monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
        monkeypatch.setattr(backup, "load_project_env", lambda: None)
        alembic("upgrade", "head")
        seed(live_url)
        target = backup.create(tmp_path / "backups")
        assert backup.verify(target, scratch_url) == []
        assert sa.inspect(sa.create_engine(scratch_url)).get_table_names() == []  # emptied again
    finally:
        with admin.connect() as c:
            c.execute(sa.text(f'DROP DATABASE IF EXISTS "{live_db}" WITH (FORCE)'))
            c.execute(sa.text(f'DROP DATABASE IF EXISTS "{scratch_db}" WITH (FORCE)'))
        admin.dispose()


def _fake_tool(folder, name, version):
    folder.mkdir(parents=True, exist_ok=True)
    tool = folder / name
    tool.write_text(f"#!/bin/sh\necho '{name} (PostgreSQL) {version}'\n")
    tool.chmod(0o755)
    return tool


def test_pg_tools_must_match_the_server_version(tmp_path, monkeypatch):
    """A newer pg_dump writes settings an older server refuses on restore: never mix versions silently."""
    newer = _fake_tool(tmp_path / "17", "pg_dump", "17.2")
    monkeypatch.setenv("PATH", str(newer.parent))
    monkeypatch.delenv("PG_BIN_DIR", raising=False)
    with pytest.raises(backup.BackupError, match=r"No pg_dump for PostgreSQL 16 .*found only .*\(17\)"):
        backup.pg_tool("pg_dump", 16)
    matching = _fake_tool(tmp_path / "16", "pg_dump", "16.6 (Ubuntu 16.6-1)")
    monkeypatch.setenv("PG_BIN_DIR", str(matching.parent))
    assert backup.pg_tool("pg_dump", 16) == str(matching)
    assert backup.pg_tool("pg_dump", 17) == str(newer)
