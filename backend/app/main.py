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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.assessments import router as assessments_router
from backend.app.api.evaluation import router as evaluation_router
from backend.app.api.handwritten import router as handwritten_router
from backend.app.api.materials import router as materials_router


app = FastAPI(
    title="Knowledge Grounded Assessment API",
    version="1.0.0",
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