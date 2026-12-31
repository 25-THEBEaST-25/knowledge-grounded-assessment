"""The startup check reports what blocks the API, never migrates or creates anything, and never prints a value."""
import sqlite3

from alembic import command
from alembic.config import Config

from backend.app.project_env import PROJECT_ROOT
from backend.scripts import preflight

SECRET = "pf-Zq8Lr2Wc6Tn4Ya9Vb3Kd7Hs1"


def _alembic(url):
    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    return cfg


def _run(monkeypatch, tmp_path, db_name, **env):
    monkeypatch.setenv("SNAPTIX_SKIP_DOTENV", "1")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / db_name}")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "files"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return preflight.run()


def _text(r):
    return "\n".join(f"{level} {t}" for level, t in r.lines)


def test_a_missing_database_is_reported_and_not_created(monkeypatch, tmp_path):
    r = _run(monkeypatch, tmp_path, "snaptix.db")
    assert r.failed and "does not exist" in _text(r) and "upgrade head" in _text(r)
    assert not (tmp_path / "snaptix.db").exists() and not (tmp_path / "files").exists()


def test_an_old_schema_blocks_start_and_is_not_migrated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'old.db'}")
    command.upgrade(_alembic(None), "0002")
    r = _run(monkeypatch, tmp_path, "old.db")
    assert r.failed and "revision 0002" in _text(r) and "Back up first" in _text(r)
    assert sqlite3.connect(tmp_path / "old.db").execute("select version_num from alembic_version").fetchone() == ("0002",)


def test_a_current_schema_starts_and_asks_for_an_admin(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'new.db'}")
    command.upgrade(_alembic(None), "head")
    r = _run(monkeypatch, tmp_path, "new.db", GEMINI_API_KEY=SECRET, FACULTY_API_KEY=SECRET, QDRANT_API_KEY=SECRET)
    assert not r.failed
    assert "no active admin account" in _text(r) and "create-admin" in _text(r)
    assert "FACULTY_API_KEY no longer used" in _text(r)
    assert SECRET not in _text(r)


def test_a_database_password_is_never_shown(monkeypatch, tmp_path):
    monkeypatch.setenv("SNAPTIX_SKIP_DOTENV", "1")
    monkeypatch.setenv("DATABASE_URL", f"postgresql+psycopg://snaptix:{SECRET}@127.0.0.1:1/snaptix")
    r = preflight.Report()
    preflight.check_database(r)
    assert r.failed and SECRET not in _text(r) and "***" in _text(r)


def test_the_admin_hint_names_the_demo_script_for_a_demo_database(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'demo.db'}")
    command.upgrade(_alembic(None), "head")
    text = _text(_run(monkeypatch, tmp_path, "demo.db"))
    assert "scripts/demo.sh admin" in text and "backend.app.cli" not in text


class _V(tuple):
    """A fake sys.version_info: ordered like the real one, with .major/.minor."""

    @property
    def major(self):
        return self[0]

    @property
    def minor(self):
        return self[1]


def test_too_old_python_is_a_blocking_problem(monkeypatch):
    monkeypatch.setattr(preflight.sys, "version_info", _V((3, 10, 0)))
    r = preflight.Report()
    preflight.check_python(r)
    assert r.failed and "3.11-3.13" in _text(r)


def test_a_supported_python_passes(monkeypatch):
    monkeypatch.setattr(preflight.sys, "version_info", _V((3, 12, 0)))
    r = preflight.Report()
    preflight.check_python(r)
    assert not r.failed and "warning" not in _text(r)


def test_too_new_python_warns_about_the_failing_install_without_blocking(monkeypatch):
    # Python 3.14+ has no PaddlePaddle/PaddleOCR wheels: the install fails even though
    # the interpreter itself runs. Preflight must warn loudly, but not pretend the API cannot start.
    monkeypatch.setattr(preflight.sys, "version_info", _V((3, 14, 0)))
    r = preflight.Report()
    preflight.check_python(r)
    assert not r.failed
    text = _text(r)
    assert "warning" in text and "3.11-3.13" in text and "python3.12" in text
