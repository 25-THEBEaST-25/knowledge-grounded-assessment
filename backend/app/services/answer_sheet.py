"""The pictures of a stored answer sheet, as OCR, faculty and the visual evaluator see them."""
from typing import List

from backend.app.services.pdf_utils import render_pdf_pages


def extension(filename: str) -> str:
    at = filename.rfind(".")
    return filename[at:].lower() if at >= 0 else ""


def page_images(filename: str, content: bytes) -> List[bytes]:
    """One image per page. A PDF is always rendered: what a person sees is what is read, never a text layer."""
    return render_pdf_pages(content) if extension(filename) == ".pdf" else [content]
