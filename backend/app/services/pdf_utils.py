from typing import List, Optional

from backend.app.services import document_sandbox
from backend.app.services.ocr_service import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

MAX_PAGES = 30


def check(content: bytes) -> None:
    """Raises ValueError, with a message for the user, for a PDF that cannot be opened or has too many pages."""
    document_sandbox.run("pdf-check", content, MAX_PAGES, timeout=document_sandbox.TEXT_TIMEOUT_SECONDS)


def render_pdf_pages(content: bytes, scale: float = 2.0, max_pages: int = MAX_PAGES,
                     timeout: Optional[int] = None) -> List[bytes]:
    """Rasterise PDF pages to PNG bytes (for OCR), within the OCR image limits. Raises ValueError on unreadable PDFs."""
    output = document_sandbox.run("pdf-pages", content, float(scale), max_pages, MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS,
                                  timeout=timeout or document_sandbox.RENDER_TIMEOUT_SECONDS)
    pages, at = [], 0
    while at < len(output):
        end = at + 8 + int.from_bytes(output[at:at + 8], "big")
        pages.append(output[at + 8:end])
        at = end
    return pages
