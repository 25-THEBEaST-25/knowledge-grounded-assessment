"""Backend for the browser tests in frontend/e2e (started by frontend/playwright.config.ts).

The real FastAPI app, services, SQLite schema and file storage run here, on a throwaway temp directory.
Only the paid/heavy providers are test doubles: the PaddleOCR engine, the Gemini call and the embedder (with an
in-memory Qdrant). Passing browser tests therefore says NOTHING about real OCR or Gemini quality.

The environment is overwritten, not defaulted, so a developer's DATABASE_URL / STORAGE_DIR / API keys can never
be used by a test run. Everyone signs in with an account; the admin is seeded from E2E_ADMIN_*."""
import io
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

WORK_DIR = Path(tempfile.mkdtemp(prefix="snaptix-e2e-"))
PORT = int(os.environ["E2E_BACKEND_PORT"])
os.environ.update(
    SNAPTIX_SKIP_DOTENV="1",
    DATABASE_URL=f"sqlite:///{WORK_DIR / 'e2e.db'}",
    STORAGE_DIR=str(WORK_DIR / "storage"),
    CORS_ORIGINS=os.environ["E2E_FRONTEND_URL"],
    GEMINI_API_KEY="",
    OCR_CACHE_ENABLED="true",
    VISUAL_EVALUATION_ENABLED="true",  # but see _only_if_named_so
)
for name in ("QDRANT_URL", "QDRANT_API_KEY", "FACULTY_API_KEY", "STUDENT_API_KEY"):
    os.environ.pop(name, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import uvicorn  # noqa: E402
from PIL import Image  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402

from backend.app.db import models as m  # noqa: E402
from backend.app.db.session import get_engine  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.services import evaluation_service, materials_service, ocr_service, orchestrator, rag_service  # noqa: E402
from backend.tests.assessment_helpers import HashEmbedder  # noqa: E402

STEP_SECONDS = 0.7  # long enough for the browser to observe PROCESSING / EVALUATING
CRASH_TITLE = "E2E unhandled server error"

_failures: Counter = Counter()
_lock = threading.Lock()


def _should_fail(key: str, times: int) -> bool:
    """True for the first `times` calls with this key, so "fails, then a retry succeeds" is deterministic."""
    with _lock:
        _failures[key] += 1
        return _failures[key] <= times


def _hidden(pixels: bytes) -> bytes:
    return bytes(sum((p & 1) << (7 - i) for i, p in enumerate(pixels[at:at + 8])) for at in range(0, len(pixels), 8))


class ScriptedOCR:
    """Returns the text the test stored in the last bit of each pixel (whitePixels in frontend/e2e/support.ts)."""

    def extract(self, image_bytes: bytes):
        pixels = Image.open(io.BytesIO(image_bytes)).convert("L").tobytes()
        length = _hidden(pixels[:32])
        script = json.loads(_hidden(pixels[32:32 + 8 * int.from_bytes(length, "big")]))
        time.sleep(STEP_SECONDS)
        if _should_fail(f"ocr:{script['id']}", script["failures"]):
            raise ocr_service.OCRUnavailableError("OCR engine unavailable (simulated).")
        conf = script["confidence"]
        lines = [ocr_service.OCRLine(t, conf, [0, i * 20, 100, i * 20 + 18]) for i, t in enumerate(script["lines"])]
        return ocr_service.OCRResult(text="\n".join(script["lines"]), lines=lines, mean_confidence=conf, engine="e2e-fake")


def scripted_gemini(_model: str, contents, rules=None):
    """A criterion is SATISFIED when its last word appears in the answer, else MISSING: correcting the OCR text
    therefore changes the marks. `[gemini-fails:N]` in an answer makes its first N calls fail. `[readings-differ]` makes
    every second reading of that answer find the first criterion MISSING."""
    if not isinstance(contents, str):
        return _scripted_look(contents)
    prompt = contents
    answer = re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", prompt, re.S).group(1)
    time.sleep(STEP_SECONDS)
    fails = re.search(r"\[gemini-fails:(\d+)\]", answer)
    if fails and _should_fail(f"llm:{answer}", int(fails.group(1))):
        raise evaluation_service.GeminiUnavailableError("Gemini is unavailable (simulated).")
    words = set(re.findall(r"[a-z-]+", answer.lower()))
    criteria = json.loads(re.search(r"<rubric_criteria>\n(.*)\n</rubric_criteria>", prompt, re.S).group(1))
    refs = re.findall(r"^\[(S\d+)\]", prompt, re.M)
    out = []
    for c in criteria:
        key = c["description"].split()[-1].lower()
        met = key in words
        out.append({"code": c["code"], "status": "SATISFIED" if met else "MISSING",
                    "evidence": key if met else "",  # an exact quote, as the prompt asks
                    "rationale": f"The answer uses '{key}'." if met else f"The answer does not mention '{key}'.",
                    "confidence": 0.95, "source_refs": refs[:1]})
    if "[readings-differ]" in answer:
        with _lock:
            _failures[f"reading:{answer}"] += 1
            second = _failures[f"reading:{answer}"] % 2 == 0
        if second:
            out[0].update(status="MISSING", evidence="", rationale="The second reading does not find it.")
    return SimpleNamespace(text=json.dumps({"criteria": out}))


def _scripted_look(contents):
    """A drawing: the fake says it sees every criterion, and names the pictures it was given."""
    time.sleep(STEP_SECONDS)
    criteria = json.loads(re.search(r"<rubric_criteria>\n(.*)\n</rubric_criteria>", contents[0].text, re.S).group(1))
    pictures = sum(1 for part in contents if part.inline_data)
    return SimpleNamespace(text=json.dumps({"criteria": [
        {"code": c["code"], "status": "SATISFIED", "evidence": f"{pictures} picture(s): an arrow labelled {c['description'].split()[-1]}",
         "ocr_quote": "", "rationale": "The arrow is there.", "confidence": 0.95, "source_refs": []} for c in criteria]}))


def _only_if_named_so(real):
    """Drawings are switched on for the whole server, but tests of both ways share one: here only for assessments with
    "drawings on" in the title."""
    return lambda run: real(run) if "drawings on" in run.db.get(m.Assessment, run.sub.assessment_id).title else []


def _crash_on_request(real):
    """An unhandled exception on demand, to check what the browser is told about a genuine HTTP 500."""
    def create_assessment(*args, **kwargs):
        if kwargs.get("title") == CRASH_TITLE:
            raise RuntimeError("secret-internal-detail")
        return real(*args, **kwargs)
    return create_assessment


def _seed_admin() -> None:
    """The first admin, as `python -m backend.app.cli create-admin` would make it: test-only values from the
    Playwright config. Everything else (faculty, students, memberships) the browser tests create through the API."""
    from backend.app.db.session import new_session
    from backend.app.services import passwords
    with new_session() as db:
        db.add(m.User(email=os.environ["E2E_ADMIN_EMAIL"], name="E2E Admin", role="admin", is_active=True,
                      password_hash=passwords.hash_password(os.environ["E2E_ADMIN_PASSWORD"])))
        db.commit()


def main() -> None:
    m.Base.metadata.create_all(get_engine())
    _seed_admin()
    ocr_service.set_ocr_backend(ScriptedOCR())
    evaluation_service._call_gemini = scripted_gemini
    orchestrator._pictures = _only_if_named_so(orchestrator._pictures)
    materials_service.create_assessment = _crash_on_request(materials_service.create_assessment)
    rag_service.set_rag(rag_service.RAG(client=QdrantClient(":memory:"), embedder=HashEmbedder(), collection="e2e"))
    # Playwright stops the server with SIGTERM, which uvicorn re-raises after its own shutdown: turn it into a
    # normal exit so that the temp directory is removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        uvicorn.run(app, host="localhost", port=PORT, log_level="warning")
    finally:
        shutil.rmtree(WORK_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
