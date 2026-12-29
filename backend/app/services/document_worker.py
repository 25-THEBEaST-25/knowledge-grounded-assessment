"""Child process that parses one uploaded PDF or DOCX. Started only by document_sandbox.run().

Reads the document from stdin and writes the result to stdout: UTF-8 text for `pdf-text` and `docx-text`; for
`pdf-pages`, every page as an 8-byte length followed by a PNG. It imports nothing from the application."""
import io
import os
import signal
import sys
import threading
import time


class Refused(Exception):
    """The message is shown to the user."""


def _limit_memory(megabytes: int) -> None:
    try:
        import resource
    except ImportError:  # Windows: only the time limit applies
        return
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (megabytes * 2**20, megabytes * 2**20))
        return

    def watch():  # macOS does not enforce RLIMIT_AS; ru_maxrss is in bytes there
        while resource.getrusage(resource.RUSAGE_SELF).ru_maxrss < megabytes * 2**20:
            time.sleep(0.05)
        os._exit(9)
    threading.Thread(target=watch, daemon=True).start()


def _pdf_text(content: bytes) -> bytes:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages).encode(errors="replace")


def _docx_text(content: bytes) -> bytes:
    import docx
    return "\n".join(p.text for p in docx.Document(io.BytesIO(content)).paragraphs).encode(errors="replace")


def _pdf_check(content: bytes, max_pages: int) -> bytes:
    """Refuses a PDF that could never be read, while its sender is still there."""
    import pypdfium2 as pdfium
    try:
        pages = len(pdfium.PdfDocument(content))
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise Refused("This PDF is protected with a password. Save it without one and upload it again.")
        raise
    if not 1 <= pages <= max_pages:
        raise Refused(f"PDF must have between 1 and {max_pages} pages (has {pages}).")
    return b""


def _pdf_pages(content: bytes, scale: float, max_pages: int, max_side: int, max_pixels: int) -> bytes:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(content)
    if not 1 <= len(pdf) <= max_pages:
        raise Refused(f"PDF must have between 1 and {max_pages} pages (has {len(pdf)}).")
    out = io.BytesIO()
    for i in range(len(pdf)):
        page = pdf[i]
        width, height = page.get_size()
        # A page may declare any size, so a PDF of a few bytes could demand gigabytes. The margins cover rounding up.
        fitted = min(scale, 0.99 * max_side / max(width, height, 1), (0.98 * max_pixels / max(width * height, 1)) ** 0.5)
        png = io.BytesIO()
        page.render(scale=fitted).to_pil().save(png, format="PNG")
        out.write(len(png.getvalue()).to_bytes(8, "big") + png.getvalue())
    return out.getvalue()


if __name__ == "__main__":
    _limit_memory(int(sys.argv[1]))
    if hasattr(signal, "alarm"):
        signal.alarm(int(sys.argv[2]))  # the parent enforces the time limit too, but may be stopped first
    operation, args = sys.argv[3], [float(a) if "." in a else int(a) for a in sys.argv[4:]]
    try:
        result = {"pdf-text": _pdf_text, "docx-text": _docx_text, "pdf-pages": _pdf_pages, "pdf-check": _pdf_check}[operation](sys.stdin.buffer.read(), *args)
    except Refused as exc:
        sys.stderr.write(str(exc))
        sys.exit(3)
    except MemoryError:
        sys.exit(9)
    sys.stdout.buffer.write(result)
