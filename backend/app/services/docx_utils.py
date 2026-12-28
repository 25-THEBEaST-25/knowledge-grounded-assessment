"""Word documents, parsed in the child process: text, tables and pictures in the order a reader meets them."""
import io
import json
import zipfile
from dataclasses import dataclass, field
from typing import List, Optional

from backend.app.services import document_sandbox
from backend.app.services.ocr_service import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

MAX_DOCX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_PICTURES = 30  # as many as a PDF may have pages
_NOT_WORD = "Could not read this DOCX file -- it may be corrupt."


@dataclass
class DocxPart:
    """Lines of typed text, or one picture, numbered from 1. `image` is None if the picture cannot be read."""
    text: str = ""
    picture: Optional[int] = None
    image: Optional[bytes] = None


@dataclass
class DocxContent:
    parts: List[DocxPart] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)  # document_worker._Docx lists them


def check(content: bytes) -> None:
    """Raises ValueError, with a message for the user, unless this is a Word document of an acceptable unpacked size."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:  # zipfile never unpacks more than the declared size
            entries = archive.infolist()
    except Exception as exc:  # zipfile raises several types for damaged archives
        raise ValueError(_NOT_WORD) from exc
    if sum(entry.file_size for entry in entries) > MAX_DOCX_UNPACKED_BYTES:
        raise ValueError("This DOCX file is too large when unpacked.")
    if not any(entry.filename.lower().startswith("word/") for entry in entries):
        raise ValueError(_NOT_WORD)


def read(content: bytes) -> DocxContent:
    """Raises DocumentTooComplexError at a limit and ValueError if the file cannot be read."""
    check(content)
    try:
        header, *pictures = document_sandbox.frames(document_sandbox.run(
            "docx-parts", content, MAX_PICTURES, MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS, MAX_DOCX_UNPACKED_BYTES,
            timeout=document_sandbox.TEXT_TIMEOUT_SECONDS))
    except document_sandbox.DocumentTooComplexError:
        raise
    except ValueError as exc:
        raise ValueError(_NOT_WORD) from exc
    data = json.loads(header)
    out = DocxContent(notes=data["notes"])
    number = 0
    for part in data["parts"]:
        if "text" in part:
            out.parts.append(DocxPart(text=part["text"]))
        else:
            number += 1
            at = part["picture"]
            out.parts.append(DocxPart(picture=number, image=None if at is None else pictures[at]))
    return out
