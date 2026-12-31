"""Checks before SNAPTIX starts: dependencies, configuration, database, schema, accounts, storage.

Run from the repository root: python -m backend.scripts.preflight   (scripts/start.sh runs it first)
Reads configuration exactly as the API does (the shell, then .env). Prints the NAMES of settings, never their values,
and the database with any password hidden. It changes nothing: it never migrates, creates or seeds a database, and
never creates the storage folder. Exit code 0 when the API can start (warnings allowed), 1 when it cannot."""
import importlib
import os
import sys
from pathlib import Path

from backend.app.project_env import PROJECT_ROOT, load_project_env

OK, WARN, FAIL = "ok", "warning", "PROBLEM"
REQUIRED = ["fastapi", "uvicorn", "sqlalchemy", "alembic", "argon2", "PIL", "multipart", "dotenv"]
OPTIONAL = {"google.genai": "AI evaluation (Gemini)", "paddleocr": "OCR of answer sheets", "qdrant_client": "Qdrant"}
REMOVED_KEYS = ("FACULTY_API_KEY", "STUDENT_API_KEY")


class Report:
    def __init__(self):
        self.lines: list[tuple[str, str]] = []

    def add(self, level: str, text: str) -> None:
        self.lines.append((level, text))

    @property
    def failed(self) -> bool:
        return any(level == FAIL for level, _ in self.lines)

    def show(self) -> None:
        for level, text in self.lines:
            print(f"  [{level}] {text}")


def check_python(r: Report) -> None:
    v = sys.version_info
    label = f"Python {v.major}.{v.minor} ({sys.executable})"
    if v < (3, 11):
        r.add(FAIL, f"{label}: SNAPTIX needs Python 3.11-3.13")
    elif v >= (3, 14):
        r.add(WARN, f"{label}: tested on Python 3.11-3.13; 3.14+ has no PaddlePaddle/PaddleOCR "
                    "wheels, so a fresh install will fail. Build the venv with python3.12 or python3.13.")
    else:
        r.add(OK, label)


def check_packages(r: Report) -> None:
    missing = [name for name in REQUIRED if not _importable(name)]
    if missing:
        r.add(FAIL, f"missing packages: {', '.join(missing)}. Run: pip install -r backend/requirements.txt")
    else:
        r.add(OK, "required packages installed")
    for name, use in OPTIONAL.items():
        if not _importable(name):
            r.add(WARN, f"{name} not installed: {use} will not work")


def _importable(name: str) -> bool:
    try:
        importlib.import_module(name)
        return True
    except Exception:  # noqa: BLE001 - a broken install counts as missing
        return False


def check_settings(r: Report) -> None:
    present = lambda name: bool(os.getenv(name, "").strip())  # noqa: E731
    r.add(OK if present("GEMINI_API_KEY") else WARN,
          "GEMINI_API_KEY is set" if present("GEMINI_API_KEY") else
          "GEMINI_API_KEY is not set: OCR works, AI evaluation will report EVALUATOR_FAILED")
    left = [k for k in REMOVED_KEYS if os.getenv(k)]
    if left:
        r.add(WARN, f"{' and '.join(left)} no longer used (sign-in is by account): delete from .env")  # noqa: S608  no SQL
    if os.getenv("SESSION_COOKIE_SECURE", "true").strip().lower() in ("0", "false", "no", "off"):
        r.add(WARN, "SESSION_COOKIE_SECURE=false: only for plain-HTTP development, never on a server")
    origins = os.getenv("CORS_ORIGINS")
    r.add(OK, "CORS_ORIGINS is set" if origins else "CORS_ORIGINS not set: http://localhost:3000 and :8000 allowed")
    if not os.getenv("QDRANT_URL"):
        r.add(OK, "QDRANT_URL not set: retrieval uses the local fallback")


def check_scanner(r: Report) -> None:
    """Not a PROBLEM if the server does not answer yet: ClamAV needs minutes to start, and until then uploads are refused."""
    from backend.app import malware_scan
    from backend.app.services.materials_service import max_upload_bytes

    if not malware_scan.address():
        r.add(WARN, "CLAMAV_ADDRESS not set: uploaded files are NOT scanned for viruses")
        return
    try:
        malware_scan.check_size(max_upload_bytes())
    except malware_scan.ScannerError as exc:
        r.add(WARN, f"virus scanner: {exc}. Every upload it cannot check is refused (503)")
    else:
        r.add(OK, "virus scanner answers and accepts files up to MAX_UPLOAD_MB")


def check_storage(r: Report) -> Path:
    folder = Path(os.getenv("STORAGE_DIR", "./storage")).resolve()
    if not folder.exists():
        r.add(WARN, f"storage folder {folder} does not exist yet; it is created at the first upload")
    elif not os.access(folder, os.W_OK):
        r.add(FAIL, f"storage folder {folder} is not writable")
    else:
        r.add(OK, f"storage folder {folder}")
    return folder


def check_database(r: Report) -> None:
    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, text

    from backend.app.db.session import database_url

    url = database_url()
    engine = create_engine(url)
    shown = engine.url.render_as_string(hide_password=True)
    kind = "DEMO database" if "demo" in (engine.url.database or "").rsplit("/", 1)[-1].lower() else "database"
    if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (None, "", ":memory:"):
        path = Path(engine.url.database)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.exists():  # connecting would create an empty file: do not
            r.add(FAIL, f"{kind} {shown} does not exist. For a new database run: "
                        "alembic -c backend/alembic.ini upgrade head")
            return
    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
            current = MigrationContext.configure(conn).get_current_revision()
            admins = None
            if current == head:  # older schemas lack the columns this reads
                admins = conn.execute(text(
                    "select count(*) from users where role = 'admin' and is_active = :t"), {"t": True}).scalar()
    except Exception as exc:  # noqa: BLE001 - report, never crash the check
        r.add(FAIL, f"cannot open {kind} {shown}: {type(exc).__name__}")
        return
    finally:
        engine.dispose()
    r.add(OK, f"{kind} {shown} reachable")
    if current != head:
        r.add(FAIL, f"schema at revision {current or 'none'}, the code needs {head}. Back up first (docs/deployment.md"
                    "#backups), then run: alembic -c backend/alembic.ini upgrade head")
        return
    r.add(OK, f"schema up to date (revision {head})")
    if not admins:
        how = ('scripts/demo.sh admin you@example.edu "Your Name"' if kind == "DEMO database" else
               'scripts/create-admin.sh you@college.edu "Your Name"')
        r.add(WARN, f"no active admin account in this {kind}. Create one (asks for the password): {how}")
    else:
        r.add(OK, f"{admins} active admin account(s)")


def run() -> Report:
    load_project_env()
    r = Report()
    check_python(r)
    check_packages(r)
    check_settings(r)
    check_scanner(r)
    check_storage(r)
    check_database(r)
    return r


def main() -> int:
    print("SNAPTIX preflight")
    r = run()
    r.show()
    print("Cannot start: fix the PROBLEM lines above." if r.failed else "Ready to start.")
    return 1 if r.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
