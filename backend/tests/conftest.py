import os
import sys
from pathlib import Path

# never load the developer's real <repo>/.env (API keys) into the test process
os.environ["SNAPTIX_SKIP_DOTENV"] = "1"

# repo root so `backend.app...` imports resolve when running `pytest backend/tests`
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_auth_throttle():
    """Every test client has the same address: wrong keys or passwords in one test must not limit the next one."""
    from backend.app.api import auth_throttle, login_throttle
    auth_throttle.reset()
    login_throttle.reset()
