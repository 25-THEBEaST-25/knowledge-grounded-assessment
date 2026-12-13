""".env loading: resolved from the repository root, shell variables win, and the
test suite never reads the real .env. Uses throwaway values in tmp_path only."""
from pathlib import Path

import pytest

from backend.app import main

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
    assert (main.PROJECT_ROOT / "backend" / "app" / "main.py").samefile(main.__file__)
    assert (main.PROJECT_ROOT / "backend" / ".env.example").is_file()


def test_variables_are_loaded_from_env_file(clean, tmp_path):
    assert main.load_project_env(_env_file(tmp_path, "from-file")) is True
    assert main.os.environ[VAR] == "from-file"


def test_shell_variables_take_precedence_over_env_file(clean, tmp_path):
    clean.setenv(VAR, "from-shell")
    main.load_project_env(_env_file(tmp_path, "from-file"))
    assert main.os.environ[VAR] == "from-shell"


def test_missing_env_file_is_harmless(clean, tmp_path):
    assert main.load_project_env(tmp_path) is False
    assert VAR not in main.os.environ


def test_skip_flag_disables_loading(clean, tmp_path):
    clean.setenv("SNAPTIX_SKIP_DOTENV", "1")
    assert main.load_project_env(_env_file(tmp_path, "from-file")) is False
    assert VAR not in main.os.environ
