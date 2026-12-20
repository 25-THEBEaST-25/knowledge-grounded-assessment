""".env loading: resolved from the repository root, shell variables win, and the
test suite never reads the real .env. Uses throwaway values in tmp_path only."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.app import project_env

VAR = "SNAPTIX_ENV_LOADING_TEST_VAR"


@pytest.fixture()
def clean(monkeypatch):
    # register VAR with monkeypatch so whatever load_dotenv writes is removed afterwards
    monkeypatch.setenv(VAR, "placeholder")
    monkeypatch.delenv(VAR)
    monkeypatch.delenv("SNAPTIX_SKIP_DOTENV", raising=False)
    return monkeypatch


def _env_file(tmp_path: Path, value: str) -> Path:
    (tmp_path / ".env").write_text(f"{VAR}={value}\n")
    return tmp_path


def test_project_root_is_the_repository_root():
    assert (project_env.PROJECT_ROOT / "backend" / "app" / "project_env.py").samefile(project_env.__file__)
    assert (project_env.PROJECT_ROOT / "backend" / ".env.example").is_file()


def test_variables_are_loaded_from_env_file(clean, tmp_path):
    assert project_env.load_project_env(_env_file(tmp_path, "from-file")) is True
    assert project_env.os.environ[VAR] == "from-file"


def test_shell_variables_take_precedence_over_env_file(clean, tmp_path):
    clean.setenv(VAR, "from-shell")
    project_env.load_project_env(_env_file(tmp_path, "from-file"))
    assert project_env.os.environ[VAR] == "from-shell"


def test_missing_env_file_is_harmless(clean, tmp_path):
    assert project_env.load_project_env(tmp_path) is False
    assert VAR not in project_env.os.environ


def test_skip_flag_disables_loading(clean, tmp_path):
    clean.setenv("SNAPTIX_SKIP_DOTENV", "1")
    assert project_env.load_project_env(_env_file(tmp_path, "from-file")) is False
    assert VAR not in project_env.os.environ


def test_importing_the_application_never_loads_env_in_test_mode():
    """evaluation_service used to load .env a second time, so tests ran with the developer's real Gemini key."""
    code = ("import dotenv, dotenv.main\n"
            "def fail(*a, **k): raise SystemExit('.env was loaded')\n"
            "dotenv.load_dotenv = dotenv.main.load_dotenv = fail\n"
            "import backend.app.main, backend.benchmarks.handwriting.__main__, backend.scripts.demo_seed\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=project_env.PROJECT_ROOT, capture_output=True, text=True,
                          env={**os.environ, "SNAPTIX_SKIP_DOTENV": "1"}, timeout=120)
    assert done.returncode == 0, done.stderr[-500:]


def test_only_project_env_loads_env_files():
    backend = project_env.PROJECT_ROOT / "backend"
    users = [p.relative_to(backend).as_posix() for folder in ("app", "benchmarks", "scripts", "alembic")
             for p in (backend / folder).rglob("*.py") if "dotenv import" in p.read_text(encoding="utf-8")]
    assert users == ["app/project_env.py"]
