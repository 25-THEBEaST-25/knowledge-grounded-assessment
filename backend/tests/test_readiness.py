"""GET /health/ready: 200 only when the database is at the current revision and the storage folder is writable."""
import sqlalchemy as sa
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401


def _stamp(engine, revision):
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        c.execute(sa.text("DELETE FROM alembic_version"))
        c.execute(sa.text("INSERT INTO alembic_version VALUES (:v)"), {"v": revision})


def test_ready_at_the_current_revision(client, db_engine):
    from backend.app.main import _schema_head
    _stamp(db_engine, _schema_head())
    r = client.get("/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready", "checks": {"database": "ok", "storage": "ok"}}


def test_not_ready_when_the_schema_is_behind(client, db_engine):
    _stamp(db_engine, "0001")
    r = client.get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["database"] == "schema_behind"


def test_not_ready_without_storage_and_says_nothing_more(client, db_engine, tmp_path, monkeypatch):
    from backend.app.main import _schema_head
    _stamp(db_engine, _schema_head())
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder")
    monkeypatch.setenv("STORAGE_DIR", str(blocker / "storage"))
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 503 and r.json() == {"status": "not_ready",
                                                 "checks": {"database": "ok", "storage": "unavailable"}}
