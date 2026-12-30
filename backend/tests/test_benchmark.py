"""The benchmark (backend/scripts/benchmark.py) works on a small class, and never touches a database, a folder or a key that is there."""
import json
import os
import subprocess
import sys
import uuid

import pytest
import sqlalchemy as sa

from backend.app.project_env import PROJECT_ROOT
from backend.scripts import benchmark
from backend.tests.account_helpers import PG_URL

SMALL = ["--students", "2", "3", "--questions", "2", "--assessments", "1", "--repeat", "2", "--uploads", "2", "--at-once", "2", "--people", "3"]


def run(tmp_path, *args) -> tuple:
    """In a process of its own, as people run it, with settings that would point at somebody's data."""
    env = {**os.environ, "SNAPTIX_SKIP_DOTENV": "1", "DATABASE_URL": f"sqlite:///{tmp_path / 'mine.db'}", "STORAGE_DIR": str(tmp_path / "mine"),
           "GEMINI_API_KEY": "not-a-key", "QDRANT_URL": "http://127.0.0.1:1", "CLAMAV_ADDRESS": "127.0.0.1:1"}
    done = subprocess.run([sys.executable, "-m", "backend.scripts.benchmark", *args], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


def check(tmp_path, *args) -> None:
    code, out = run(tmp_path, *SMALL, "--json", str(tmp_path / "out.json"), *args)
    assert code == 0, out
    assert "Faked: text recognition and Gemini" in out and "Uploads of" in out
    first, second = json.loads((tmp_path / "out.json").read_text())["runs"]
    assert (first["students"], second["students"]) == (2, 3)
    assert set(first["reads"]) == set(second["reads"]) and len(first["reads"]) > 20
    assert all(r["queries"] > 0 and 0 < r["median_ms"] <= r["p95_ms"] for r in first["reads"].values())
    assert [(c["people"], c["requests"]) for c in second["crowds"]] == [(3, 3 * benchmark.CROWD_REQUESTS)] and "3 people reading at once" in out
    assert {name for name in first["reads"] if first["reads"][name]["queries"] != second["reads"][name]["queries"]} == set()
    assert not (tmp_path / "mine.db").exists() and not (tmp_path / "mine").exists()


def test_a_small_class_on_a_database_of_its_own(tmp_path):
    check(tmp_path)


def test_percentiles():
    assert benchmark._figures([i / 1000 for i in range(100, 0, -1)]) == {"requests": 100, "median_ms": 50.5, "p95_ms": 95.0}
    assert benchmark._figures([0.002]) == {"requests": 1, "median_ms": 2.0, "p95_ms": 2.0}


def test_an_existing_sqlite_file_is_refused(tmp_path):
    code, out = run(tmp_path, "--postgres-url", f"sqlite:///{tmp_path / 'theirs.db'}")
    assert code == 2 and "takes a PostgreSQL database" in out and not (tmp_path / "theirs.db").exists()


@pytest.mark.skipif(not PG_URL, reason="set SNAPTIX_TEST_POSTGRES_URL to a scratch database")
def test_postgres_a_database_with_anything_in_it_is_refused_and_an_empty_one_is_left_empty(tmp_path):
    base, name = sa.make_url(PG_URL), f"bench_{uuid.uuid4().hex[:10]}"
    url = base.set(database=name).render_as_string(hide_password=False)
    admin = sa.create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text(f'CREATE DATABASE "{name}"'))
    engine = sa.create_engine(url)
    try:
        check(tmp_path, "--postgres-url", url)
        benchmark.refuse_unless_empty(url)  # empty again
        with engine.begin() as c:
            c.execute(sa.text("create schema elsewhere"))
            c.execute(sa.text("create table elsewhere.notes (t text)"))
            c.execute(sa.text("insert into elsewhere.notes values ('mine')"))
        code, out = run(tmp_path, *SMALL, "--postgres-url", url)
        assert code == 2 and "not empty" in out and base.password not in out
        with engine.connect() as c:
            assert c.execute(sa.text("select t from elsewhere.notes")).scalars().all() == ["mine"]
            assert sa.inspect(c).get_table_names() == []
    finally:
        engine.dispose()
        with admin.connect() as c:
            c.execute(sa.text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
