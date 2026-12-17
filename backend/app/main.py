import os
from pathlib import Path

from dotenv import load_dotenv

# backend/app/main.py -> parents[0]=app, [1]=backend, [2]=repository root
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_project_env(root: Path = PROJECT_ROOT) -> bool:
    """Load <repository root>/.env. Variables already set in the shell win (override=False).
    Skipped when SNAPTIX_SKIP_DOTENV=1 so the test suite never picks up a developer's real keys."""
    if os.getenv("SNAPTIX_SKIP_DOTENV") == "1":
        return False
    return load_dotenv(root / ".env", override=False)


load_project_env()

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.assessments import router as assessments_router
from backend.app.api.evaluation import router as evaluation_router
from backend.app.api.handwritten import router as handwritten_router
from backend.app.api.materials import router as materials_router
from backend.app.db.session import new_session
from backend.app.services import submission_service

logger = logging.getLogger(__name__)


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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    release_interrupted_evaluations()
    release_interrupted_processing()
    yield


app = FastAPI(
    title="Knowledge Grounded Assessment API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(evaluation_router)
app.include_router(handwritten_router)
app.include_router(materials_router)
app.include_router(assessments_router)


@app.get("/")
def root():
    return {"message": "Backend is running"}


@app.get("/health")
def health():
    return {"status": "healthy"}