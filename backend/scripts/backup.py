"""Back up SNAPTIX (database + uploaded files) and prove a backup can be restored.

    python -m backend.scripts.backup create [--dest DIR] [--keep N]
    python -m backend.scripts.backup verify BACKUP_DIR [--scratch-url URL]

Run from the repository root (scripts/backup.sh does). Configuration is read as the API reads it (the shell, then .env).

create  Writes DEST/<UTC time>/ (default DEST: ~/snaptix-backups, mode 700) with
          database.sqlite3 (SQLite: the online backup API, safe while the API runs) or database.dump (PostgreSQL:
          pg_dump --format=custom; the password goes through PGPASSWORD, never the command line),
          storage.tar.gz (STORAGE_DIR), and manifest.json: schema revision, row count and content fingerprint of every
          table, SHA-256 of each file in the archive and of both backup files. Files are mode 600.
        The backup is then checked (SQLite: integrity_check, and the fingerprints read back from the copy).
        --keep N deletes the oldest backups made by this tool beyond the newest N; without it nothing is deleted.
verify  Restores into a scratch place and compares everything with the manifest; the live database and STORAGE_DIR are
        never opened. SQLite: a temporary copy. PostgreSQL: --scratch-url (or RESTORE_CHECK_DATABASE_URL), an EMPTY
        database, which is emptied again afterwards. Exit code 0 only if every check passes.

It never writes to the live database or the storage folder, and never prints a password."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.engine import make_url

from backend.app.project_env import load_project_env

TOOL_VERSION = 1
STAMP = "%Y-%m-%d_%H%M%S"


class BackupError(RuntimeError):
    pass


# ---------- helpers ----------
def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def database_url() -> str:
    return os.getenv("DATABASE_URL") or "sqlite:///./snaptix_dev.db"


def _sqlite_path(url: str) -> Path:
    database = make_url(url).database
    if not database or database == ":memory:":
        raise BackupError("An in-memory SQLite database cannot be backed up.")
    return Path(database).resolve()


def redacted(url: str) -> str:
    return make_url(url).render_as_string(hide_password=True)


def fingerprint(engine: sa.Engine, conn: sa.Connection | None = None) -> dict:
    """{table: {"rows": n, "sha256": hash of every row}}: identical data gives identical fingerprints. With `conn`, read
    inside that connection's transaction (and snapshot)."""
    if conn is None:
        with engine.connect() as c:
            return fingerprint(engine, c)
    meta = sa.MetaData()
    meta.reflect(conn)
    out = {}
    for table in sorted(meta.tables.values(), key=lambda t: t.name):
        names = sorted(table.columns.keys())
        rows = sorted(repr(tuple(r)) for r in conn.execute(sa.select(*[table.c[n] for n in names])))
        h = hashlib.sha256()
        for row in rows:
            h.update(row.encode("utf-8"))
            h.update(b"\n")
        out[table.name] = {"rows": len(rows), "sha256": h.hexdigest()}
    return out


def _revision(engine: sa.Engine) -> str | None:
    try:
        with engine.connect() as c:
            return c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
    except sa.exc.SQLAlchemyError:
        return None


def _storage_files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _pg_env(url: str) -> tuple[list[str], dict]:
    """libpq arguments without the password, and an environment carrying it."""
    u = make_url(url)
    args = ["--host", u.host or "localhost", "--port", str(u.port or 5432), "--username", u.username or "",
            "--dbname", u.database or ""]
    env = {**os.environ}
    if u.password:
        env["PGPASSWORD"] = u.password
    return args, env


def _server_major(conn) -> int:
    return int(conn.execute(sa.text("SHOW server_version_num")).scalar()) // 10000


def pg_tool(name: str, server_major: int) -> str:
    """The pg_dump/pg_restore whose major version is the server's. A newer pg_dump writes settings an older server
    rejects on restore (e.g. 17's transaction_timeout on 16), so a backup must be made and checked with matching
    tools. Looks in PG_BIN_DIR, then where Debian/Ubuntu and Homebrew install each version side by side, then PATH."""
    places = [os.getenv("PG_BIN_DIR"), f"/usr/lib/postgresql/{server_major}/bin",
              f"/opt/homebrew/opt/postgresql@{server_major}/bin", f"/usr/local/opt/postgresql@{server_major}/bin"]
    found = []
    for tool in [str(Path(d) / name) for d in places if d] + [shutil.which(name)]:
        if not tool or not os.access(tool, os.X_OK):
            continue
        out = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout
        match = re.search(r"\b(\d+)(?:\.\d+)+", out)
        major = int(match.group(1)) if match else None
        if major == server_major:
            return tool
        found.append(f"{tool} ({major})")
    raise BackupError(f"No {name} for PostgreSQL {server_major} was found"
                      + (f"; found only {', '.join(found)}" if found else "")
                      + f". Install the PostgreSQL {server_major} client tools, or set PG_BIN_DIR to their folder.")


def _run(cmd: list[str], env: dict, what: str, stdout=None) -> None:
    """cmd[0] is a path from pg_tool()."""
    tool = cmd[0]
    name = Path(tool).name
    proc = subprocess.run([tool, *cmd[1:]], env=env, stdout=stdout, stderr=subprocess.PIPE, text=False)
    if proc.returncode != 0:
        raise BackupError(f"{name} failed ({what}): {proc.stderr.decode(errors='replace').strip()[:400]}")


# ---------- create ----------
def create(dest: Path, keep: int | None = None, now: datetime | None = None) -> Path:
    load_project_env()
    url = database_url()
    storage_root = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()
    stamp = (now or datetime.now(timezone.utc)).strftime(STAMP)
    target = _private_dir(dest) / stamp
    if target.exists():
        raise BackupError(f"{target} already exists.")
    target.mkdir(mode=0o700)
    manifest: dict = {"tool_version": TOOL_VERSION, "created_at": stamp, "database_url": redacted(url),
                      "storage_dir": str(storage_root)}
    try:
        if url.startswith("sqlite"):
            src = _sqlite_path(url)
            if not src.is_file():
                raise BackupError(f"The SQLite database {src} does not exist.")
            copy = target / "database.sqlite3"
            source = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
            dst = sqlite3.connect(copy)
            with dst:
                source.backup(dst)
            dst.close()
            source.close()
            check = sqlite3.connect(copy).execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise BackupError(f"The backup copy failed its integrity check: {check}")
            engine = sa.create_engine(f"sqlite:///{copy}", hide_parameters=True)
            manifest.update(database="sqlite", database_file=copy.name)
        elif url.startswith("postgresql"):
            dump = target / "database.dump"
            args, env = _pg_env(url)
            engine = sa.create_engine(url, hide_parameters=True)
            # One snapshot for both: pg_dump and the fingerprints see exactly the same data, even while users work.
            with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn, conn.begin():
                snapshot = conn.execute(sa.text("SELECT pg_export_snapshot()")).scalar()
                major = _server_major(conn)
                tool = pg_tool("pg_dump", major)
                manifest["postgres_major"] = major
                with dump.open("wb") as out:
                    _run([tool, "--format=custom", "--no-owner", "--no-privileges", f"--snapshot={snapshot}",
                          *args], env, "backup", stdout=out)
                manifest["tables"] = fingerprint(engine, conn)
                manifest["revision"] = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            manifest.update(database="postgresql", database_file=dump.name)
        else:
            raise BackupError("Only SQLite and PostgreSQL databases are supported.")
        if manifest["database"] == "sqlite":  # read back from the copy itself
            manifest["revision"] = _revision(engine)
            manifest["tables"] = fingerprint(engine)
        engine.dispose()

        archive = target / "storage.tar.gz"
        files = _storage_files(storage_root) if storage_root.is_dir() else {}
        with tarfile.open(archive, "w:gz") as tar:
            if storage_root.is_dir():
                tar.add(storage_root, arcname="storage")
        manifest["storage"] = {"files": files, "count": len(files),
                               "bytes": sum((storage_root / f).stat().st_size for f in files)}
        manifest["checksums"] = {p.name: _sha256_file(p) for p in (target / manifest["database_file"], archive)}
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
        for p in target.iterdir():
            p.chmod(0o600)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)  # never leave a half-made backup that looks complete
        raise
    if keep is not None:
        prune(dest, keep)
    return target


def backups(dest: Path) -> list[Path]:
    """Backups made by this tool, oldest first."""
    out = []
    for p in dest.iterdir() if dest.is_dir() else []:
        try:
            datetime.strptime(p.name, STAMP)
        except ValueError:
            continue
        if (p / "manifest.json").is_file():
            out.append(p)
    return sorted(out, key=lambda p: p.name)


def prune(dest: Path, keep: int) -> list[Path]:
    if keep < 1:
        raise BackupError("--keep must be at least 1.")
    old = backups(dest)[:-keep]
    for p in old:
        shutil.rmtree(p)
    return old


# ---------- verify ----------
def _compare(manifest: dict, engine: sa.Engine, problems: list[str]) -> None:
    revision = _revision(engine)
    if revision != manifest.get("revision"):
        problems.append(f"schema revision {revision} != {manifest.get('revision')}")
    got = fingerprint(engine)
    for table, want in manifest["tables"].items():
        have = got.get(table)
        if have is None:
            problems.append(f"table {table} is missing")
        elif have != want:
            problems.append(f"table {table}: {have['rows']} rows / content differs from the backup's "
                            f"{want['rows']} rows" if have["sha256"] != want["sha256"] else f"table {table} differs")
    for table in set(got) - set(manifest["tables"]):
        problems.append(f"unexpected table {table}")


def verify(backup: Path, scratch_url: str | None = None) -> list[str]:
    """Problems found; an empty list means the backup restores to exactly what was recorded."""
    manifest = json.loads((backup / "manifest.json").read_text())
    problems: list[str] = []
    for name, want in manifest["checksums"].items():
        if not (backup / name).is_file():
            problems.append(f"{name} is missing")
        elif _sha256_file(backup / name) != want:
            problems.append(f"{name} does not match its checksum: the backup was changed or damaged")
    if problems:
        return problems

    with tempfile.TemporaryDirectory(prefix="snaptix-restore-check-") as tmp:
        tmp_path = Path(tmp)
        if manifest["database"] == "sqlite":
            copy = tmp_path / "restored.sqlite3"
            shutil.copyfile(backup / manifest["database_file"], copy)
            con = sqlite3.connect(copy)
            if (check := con.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
                problems.append(f"integrity_check: {check}")
            if bad := con.execute("PRAGMA foreign_key_check").fetchall():
                problems.append(f"{len(bad)} foreign key violation(s)")
            con.close()
            engine = sa.create_engine(f"sqlite:///{copy}", hide_parameters=True)
            _compare(manifest, engine, problems)
            engine.dispose()
        else:
            url = scratch_url or os.getenv("RESTORE_CHECK_DATABASE_URL")
            if not url:
                return ["PostgreSQL: give --scratch-url (an empty database) to restore into"]
            engine = sa.create_engine(url, hide_parameters=True)
            if sa.inspect(engine).get_table_names():
                engine.dispose()
                return ["the scratch database is not empty: refusing to restore into it"]
            args, env = _pg_env(url)
            with engine.connect() as c:
                major = _server_major(c)
            if manifest.get("postgres_major", major) != major:
                problems.append(f"the backup was made from PostgreSQL {manifest['postgres_major']}; the scratch "
                                f"database is PostgreSQL {major}: restore checks need the same version")
                engine.dispose()
                return problems
            try:
                _run([pg_tool("pg_restore", major), "--no-owner", "--no-privileges", "--exit-on-error", *args,
                      str(backup / manifest["database_file"])], env, "restore check")
                _compare(manifest, engine, problems)
            finally:
                with engine.begin() as c:  # it was empty before: leave it empty
                    c.execute(sa.text("DROP SCHEMA public CASCADE"))
                    c.execute(sa.text("CREATE SCHEMA public"))
                engine.dispose()

        restored = tmp_path / "storage"
        with tarfile.open(backup / "storage.tar.gz", "r:gz") as tar:
            tar.extractall(tmp_path, filter="data")  # refuses absolute paths, links out and special files
        files = _storage_files(restored) if restored.is_dir() else {}
        if files != manifest["storage"]["files"]:
            missing = set(manifest["storage"]["files"]) - set(files)
            changed = {f for f in files if manifest["storage"]["files"].get(f) not in (None, files[f])}
            problems.append(f"storage differs: {len(missing)} missing, {len(changed)} changed, "
                            f"{len(set(files) - set(manifest['storage']['files']))} unexpected")
    return problems


# ---------- command line ----------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.scripts.backup", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--dest", type=Path, default=Path(os.getenv("BACKUP_DIR", "~/snaptix-backups")).expanduser())
    c.add_argument("--keep", type=int)
    v = sub.add_parser("verify")
    v.add_argument("backup", type=Path)
    v.add_argument("--scratch-url")
    a = parser.parse_args(argv)
    load_project_env()
    try:
        if a.cmd == "create":
            target = create(a.dest.expanduser(), a.keep)
            m = json.loads((target / "manifest.json").read_text())
            rows = sum(t["rows"] for t in m["tables"].values())
            print(f"Backup written: {target}")
            print(f"  database {m['database']} at revision {m['revision']}: {len(m['tables'])} tables, {rows} rows")
            print(f"  storage: {m['storage']['count']} files, {m['storage']['bytes']} bytes")
            print(f"Check it can be restored: python -m backend.scripts.backup verify {target}")
            return 0
        problems = verify(a.backup.expanduser(), a.scratch_url)
        if problems:
            print(f"Restore check FAILED for {a.backup}:")
            for p in problems:
                print(f"  - {p}")
            return 1
        print(f"Restore check passed for {a.backup}: database and every file match the manifest.")
        return 0
    except (BackupError, OSError, sa.exc.SQLAlchemyError, json.JSONDecodeError, KeyError) as exc:
        print(f"Backup tool error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

