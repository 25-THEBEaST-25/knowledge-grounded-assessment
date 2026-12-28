import json
from typing import List, Optional, Sequence

from backend.app.services import document_sandbox
from backend.app.services.ocr_service import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

MAX_PAGES = 30


def render_pdf_pages(content: bytes, scale: float = 2.0, max_pages: int = MAX_PAGES,
                     timeout: Optional[int] = None, only: Sequence[int] = ()) -> List[bytes]:
    """Rasterise PDF pages to PNG bytes (for OCR), within the OCR image limits. Raises ValueError on unreadable PDFs. One
    damaged page is b"", so that the others keep their numbers. `only`: just these pages, numbered from 1."""
    return document_sandbox.frames(document_sandbox.run(
        "pdf-pages", content, float(scale), max_pages, MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS, *only,
        timeout=timeout or document_sandbox.RENDER_TIMEOUT_SECONDS))


def check(content: bytes) -> None:
    """Raises ValueError, with a message for the user, for a PDF that cannot be opened or has too many pages."""
    document_sandbox.run("pdf-check", content, MAX_PAGES, timeout=document_sandbox.TEXT_TIMEOUT_SECONDS)


def pdf_text_layers(content: bytes) -> List[str]:
    """The text layer of each page, "" where there is none. It may hold text that nobody sees on the page."""
    return json.loads(document_sandbox.run("pdf-texts", content, timeout=document_sandbox.TEXT_TIMEOUT_SECONDS))
