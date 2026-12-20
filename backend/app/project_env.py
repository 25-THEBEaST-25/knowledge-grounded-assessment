"""The only place that loads .env. Importing a service must never do it: the test suite would receive real keys."""
import os
from pathlib import Path

from dotenv import load_dotenv

# backend/app/project_env.py -> parents[0]=app, [1]=backend, [2]=repository root
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_project_env(root: Path = PROJECT_ROOT) -> bool:
    """Load <repository root>/.env. Variables already set in the shell win (override=False).
    Skipped when SNAPTIX_SKIP_DOTENV=1 so the test suite never picks up a developer's real keys."""
    if os.getenv("SNAPTIX_SKIP_DOTENV") == "1":
        return False
    return load_dotenv(root / ".env", override=False)
