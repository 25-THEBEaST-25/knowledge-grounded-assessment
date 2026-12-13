import os
import sys
from pathlib import Path

# never load the developer's real <repo>/.env (API keys) into the test process
os.environ["SNAPTIX_SKIP_DOTENV"] = "1"

# repo root so `backend.app...` imports resolve when running `pytest backend/tests`
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
