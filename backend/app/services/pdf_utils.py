import io
from typing import List

from backend.app.services.ocr_service import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS


def _safe_scale(width: float, height: float, scale: float) -> float:
    """`scale`, reduced if the bitmap would exceed the image limits: page size is free to declare, so a PDF of a few
    bytes could otherwise demand gigabytes. The margin covers rounding up to whole pixels."""
    return min(scale, 0.99 * MAX_IMAGE_DIMENSION / max(width, height, 1), (0.98 * MAX_IMAGE_PIXELS / max(width * height, 1)) ** 0.5)


def render_pdf_pages(content: bytes, scale: float = 2.0, max_pages: int = 30) -> List[bytes]:
    """Rasterise PDF pages to PNG bytes (for OCR). Raises ValueError on unreadable PDFs."""
    import pypdfium2 as pdfium
    try:
        pdf = pdfium.PdfDocument(content)
        n = len(pdf)
        if n == 0 or n > max_pages:
            raise ValueError(f"PDF must have between 1 and {max_pages} pages (has {n}).")
        out = []
        for i in range(n):
            buf = io.BytesIO()
            page = pdf[i]
            page.render(scale=_safe_scale(*page.get_size(), scale)).to_pil().save(buf, format="PNG")
            out.append(buf.getvalue())
        return out
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Could not read this PDF.") from exc
