"""The API for a rehearsal of docs/DEMO.md (scripts/demo.sh rehearse): the real application on a new demo database, with the real OCR
engine and, if GEMINI_API_KEY is set, the real Gemini. Nothing is a stand-in. frontend/rehearsal drives the pages.

Everything it writes goes to the folder named by REHEARSAL_DIR, which is made anew each time and holds made-up data only. No
.env is read here and no other database is ever opened: the settings below replace whatever the environment has."""
import os
import shutil
import subprocess
import sys
from pathlib import Path


def prepare(folder: Path) -> dict:
    """An empty folder with a migrated database, the files of the demonstration and an admin. Returns the environment."""
    marker = folder / "rehearsal.txt"
    if folder.exists():
        if any(folder.iterdir()) and not marker.exists():
            raise SystemExit(f"refusing: {folder} was not made by a rehearsal")
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    marker.write_text("Made by backend/scripts/rehearse.py. Deleted by the next rehearsal.\n", encoding="utf-8")
    env = {**os.environ, "SNAPTIX_SKIP_DOTENV": "1", "DATABASE_URL": f"sqlite:///{folder / 'demo.db'}", "STORAGE_DIR": str(folder / "demo_storage"),
           "QDRANT_COLLECTION": "snaptix_demo_rehearsal", "QDRANT_URL": os.getenv("QDRANT_URL") or ":memory:",
           "CORS_ORIGINS": os.environ["REHEARSAL_WEB_URL"]}
    python = [sys.executable, "-m"]
    subprocess.run([*python, "alembic", "-c", "backend/alembic.ini", "upgrade", "head"], env=env, check=True)
    subprocess.run([*python, "backend.scripts.demo_seed", "--out", str(folder / "files")], env=env, check=True)
    subprocess.run([*python, "backend.app.cli", "create-admin", "--email", "admin@demo.example", "--name", "Demo Admin", "--password-stdin", "--yes"],
                   env=env, check=True, input=os.environ["REHEARSAL_PASSWORD"] + "\n", text=True)
    return env


def main() -> None:
    env = prepare(Path(os.environ["REHEARSAL_DIR"]).resolve())
    os.execve(sys.executable, [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "localhost",  # noqa: S606
                               "--port", os.environ["REHEARSAL_API_PORT"], "--log-level", "warning"], env)


if __name__ == "__main__":
    main()
