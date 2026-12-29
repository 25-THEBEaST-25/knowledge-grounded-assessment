import os

from backend.app.project_env import load_project_env

load_project_env()

import logging
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from backend.app import origins
from backend.app.api.accounts import router as accounts_router
from backend.app.api.analytics import router as analytics_router
from backend.app.api.assessments import router as assessments_router
from backend.app.api.evaluation import router as evaluation_router
from backend.app.api.handwritten import router as handwritten_router
from backend.app.api.materials import router as materials_router
from backend.app.api.programmes import router as programmes_router
from backend.app.api.students import router as students_router
from backend.app.db.session import new_session
from backend.app.http_limits import BodySizeLimitMiddleware, AuthBeforeBodyMiddleware, SecurityHeadersMiddleware
from backend.app.malware_scan import scan_uploads
from backend.app.services import submission_service

logger = logging.getLogger(__name__)
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging() -> None:
    """Give the application's own log messages a time, level and source. Uvicorn formats only its own loggers, so
    without this the app's warnings reach the console through Python's bare fallback. LOG_LEVEL (default INFO) sets the
    level; DEBUG logs Gemini responses, which contain student answers: never use it with real data. Does nothing when
    the host program (tests, a process manager) has configured logging already."""
    root = logging.getLogger()
    if root.handlers:
        return
    name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = logging.getLevelName(name)
    logging.basicConfig(level=level if isinstance(level, int) else logging.INFO, format=LOG_FORMAT)
    if not isinstance(level, int):
        logger.warning("LOG_LEVEL=%s is not a level; using INFO.", name[:20])


def release_interrupted_evaluations() -> None:
    """Evaluations run as in-process background tasks, so none survive a restart: release any
    submission a previous process left in EVALUATING. Never blocks startup."""
    try:
        released = submission_service.release_interrupted_evaluations(new_session)
        if released:
            logger.warning("Released %d submission(s) left EVALUATING by an interrupted run.", released)
    except Exception:
        logger.exception("Could not release interrupted evaluations at startup; affected submissions stay "
                         "EVALUATING until the next start.")


def release_interrupted_processing() -> None:
    """Processing also runs as an in-process background task: mark any submission a previous process left in
    PROCESSING as FAILED so it can be retried. Never blocks startup."""
    try:
        released = submission_service.release_interrupted_processing(new_session)
        if released:
            logger.warning("Marked %d submission(s) left PROCESSING by an interrupted run as FAILED.", released)
    except Exception:
        logger.exception("Could not release interrupted processing at startup; affected submissions stay "
                         "PROCESSING until the next start.")


REMOVED_KEYS = ("FACULTY_API_KEY", "STUDENT_API_KEY")


def warn_about_removed_keys() -> None:
    """The shared role keys were replaced by individual accounts. A key still set in .env grants nothing; say so, so it
    can be deleted. Only the variable's name is logged, never its value."""
    left = [name for name in REMOVED_KEYS if os.getenv(name)]
    if left:
        logger.warning("%s no longer used: sign-in is by individual accounts only. Remove from .env.", " and ".join(left))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    warn_about_removed_keys()
    origins.log_problems()
    release_interrupted_evaluations()
    release_interrupted_processing()
    yield


# The interactive API documentation describes every route to anyone who can reach the server, so it is asked for.
API_DOCS = os.getenv("API_DOCS", "").strip().lower() in {"1", "true", "yes", "on"}

app = FastAPI(
    title="Knowledge Grounded Assessment API",
    version="1.0.0",
    docs_url="/docs" if API_DOCS else None,
    redoc_url="/redoc" if API_DOCS else None,
    openapi_url="/openapi.json" if API_DOCS else None,
    lifespan=lifespan,
    dependencies=[Depends(scan_uploads)],  # before every route, so that no upload route can forget it
)


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc: RequestValidationError):
    """FastAPI's default 422 without the submitted values: echoing Infinity or NaN back is itself a server error."""
    return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]}, status_code=422)


@app.exception_handler(DataError)
async def unstorable_value(_request, exc: DataError):
    """PostgreSQL refused a value: too long, out of range, or with a NUL. It came with the request (request bodies refuse a
    NUL earlier, schemas/request_body.py; this also covers addresses and forms). The transaction was rolled back."""
    logger.warning("The database refused a value: %s", type(exc.orig).__name__)
    return JSONResponse({"detail": "A value in this request cannot be stored. Nothing was saved."}, status_code=422)


class UnhandledErrorMiddleware:
    """Answer an unhandled exception with a generic JSON 500 from inside CORSMiddleware. Starlette's own 500 is
    sent outside it, without CORS headers, so the browser hides it and the UI reports the backend as unreachable.
    The exception is re-raised: the server still logs the traceback, and nothing internal reaches the client."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = False

        async def tracking_send(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            if scope["type"] == "http" and not started:
                await JSONResponse({"detail": "Internal server error. The request was not completed."},
                                   status_code=500)(scope, receive, send)
            raise


app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(AuthBeforeBodyMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# Credentials (the session cookie) only for the exact origins in CORS_ORIGINS, never a wildcard: see origins.py.
# Requests that change something are also checked against the same list, and need the CSRF token (api/accounts.py).
app.add_middleware(  # added last, so it wraps the middleware above
    CORSMiddleware,
    allow_origins=origins.allowed(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
    expose_headers=["Content-Disposition"],  # the name of an exported report
)

app.include_router(evaluation_router)
app.include_router(handwritten_router)
app.include_router(materials_router)
app.include_router(assessments_router)
app.include_router(accounts_router)
app.include_router(students_router)
app.include_router(analytics_router)
app.include_router(programmes_router)


@app.get("/")
def root():
    return {"message": "Backend is running"}


@app.get("/health")
def health():
    """Liveness: the process answers. Does not touch the database."""
    return {"status": "healthy"}


@lru_cache(maxsize=1)
def _schema_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from backend.app.project_env import PROJECT_ROOT

    cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


@app.get("/health/ready")
def ready():
    """Readiness, for a load balancer or monitor: the database answers at the current schema revision and the storage
    folder is writable. 503 otherwise. Says which check failed, never why in detail (that is in the log)."""
    from sqlalchemy import text

    from backend.app.services import storage

    checks = {}
    try:
        with new_session() as db:
            revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        checks["database"] = "ok" if revision == _schema_head() else "schema_behind"
    except Exception:  # noqa: BLE001 -- any failure means not ready; the detail goes to the log only
        logger.exception("Readiness check: the database did not answer.")
        checks["database"] = "unavailable"
    try:
        folder = storage.root()
        checks["storage"] = "ok" if folder.is_dir() and os.access(folder, os.W_OK) else "unavailable"
    except OSError:
        logger.exception("Readiness check: the storage folder is not usable.")
        checks["storage"] = "unavailable"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ready" if ok else "not_ready", "checks": checks}, status_code=200 if ok else 503)