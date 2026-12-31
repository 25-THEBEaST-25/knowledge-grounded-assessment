"""Reads a stored answer sheet: its pages, or the typed text and pictures of a DOCX, with what went wrong on each.

One page that cannot be read does not lose the others: it is reported as a flag, and only a sheet of which nothing can be
read fails. The flags are review reasons (frontend/app/lib/reviewReasons.ts has their words): PAGE_<problem>:<number> or
PICTURE_<problem>:<number> with the problems of page_quality.py, UNREADABLE or UNPLACED; PDF_TEXT_DIFFERS:<page>; and
DOCX_<note> for the notes of document_worker._Docx."""
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from backend.app.services import docx_utils, page_quality, pdf_utils, policy
from backend.app.services.answer_mapping import AnswerSheetMapper, DocumentPart
from backend.app.services.ocr_service import OCRLine, OCRResult, OCRUnavailableError, decode_image

logger = logging.getLogger(__name__)

MAX_TYPED_CHARS = 200_000
OcrFn = Callable[[bytes], OCRResult]


def extension(filename: str) -> str:
    at = filename.rfind(".")
    return filename[at:].lower() if at >= 0 else ""


def page_images(filename: str, content: bytes) -> List[bytes]:
    """One image per page (per picture of a DOCX), b"" for one that cannot be shown. A PDF is always rendered: what a person
    sees is what is read, never a text layer."""
    if extension(filename) == ".pdf":
        return pdf_utils.render_pdf_pages(content)
    if extension(filename) == ".docx":
        return [part.image or b"" for part in docx_utils.read(content).parts if part.picture]
    return [content]


@dataclass
class SheetPart:
    number: int  # of the page or the picture, from 1; 0 for typed text
    kind: str  # "page" | "picture" | "typed"
    ocr: Optional[OCRResult] = None  # None: it could not be read
    size: Optional[List[int]] = None  # width and height of the image in which the OCR boxes are measured
    problems: List[str] = field(default_factory=list)


@dataclass
class SheetReading:
    parts: List[SheetPart]
    notes: List[str] = field(default_factory=list)  # flags of the whole document
    unplaced: List[int] = field(default_factory=list)

    @property
    def is_document(self) -> bool:
        return any(part.kind != "page" for part in self.parts)

    def map_into(self, mapper: AnswerSheetMapper) -> None:
        if self.is_document:
            mapper.add_document([DocumentPart(p.ocr, p.number or None, p.size) for p in self.parts])
            self.unplaced = mapper.unplaced_pictures
            return
        for part in self.parts:
            if part.ocr is None:
                mapper.add_unread_page()
            else:
                mapper.add_page(part.number, part.ocr, part.size)

    def flags(self) -> List[str]:
        return ([f"{part.kind.upper()}_{problem}:{part.number}" for part in self.parts for problem in part.problems]
                + [f"PICTURE_UNPLACED:{number}" for number in self.unplaced] + self.notes)

    def confidence(self) -> float:
        read = [part.ocr.mean_confidence for part in self.parts if part.ocr]
        return round(sum(read) / len(read), 4) if read else 0.0

    def record(self) -> Dict:
        """How each part was read, kept with every answer: the flags in review_reasons are replaced by an evaluation."""
        return {"parts": [{"kind": part.kind, "number": part.number, "method": "typed" if part.kind == "typed" else "ocr",
                           "confidence": part.ocr.mean_confidence if part.ocr else None, "problems": part.problems}
                          for part in self.parts], "flags": self.flags()}


def read_pages(images: Sequence[bytes], ocr_fn: OcrFn, pdf: Optional[bytes] = None) -> SheetReading:
    """`pdf`: the PDF the images were rendered from, to compare its text layer with what was read."""
    parts = _read_images("page", dict(enumerate(images, start=1)), ocr_fn)
    return SheetReading(parts, notes=_different_text_layers(pdf, parts) if pdf else [])


def read_docx(content: bytes, ocr_fn: OcrFn) -> SheetReading:
    document = docx_utils.read(content)
    if sum(len(part.text) for part in document.parts) > MAX_TYPED_CHARS:
        raise ValueError(f"This document has more than {MAX_TYPED_CHARS:,} characters of text.")
    pictures = {part.picture: part.image for part in document.parts if part.picture}
    typed = any(part.text.strip() for part in document.parts)
    if not typed and not pictures:
        raise ValueError("No text or picture was found in this document.")
    read = {part.number: part for part in _read_images("picture", pictures, ocr_fn, others=typed)}
    parts = [read[part.picture] if part.picture else SheetPart(0, "typed", _typed(part.text)) for part in document.parts
             if part.picture or part.text.strip()]
    return SheetReading(parts, notes=[f"DOCX_{note}" for note in document.notes])


def _typed(text: str) -> OCRResult:
    lines = [OCRLine(line.strip(), 1.0, [0, 0, 0, 0]) for line in text.splitlines() if line.strip()]
    return OCRResult(text="\n".join(line.text for line in lines), lines=lines, mean_confidence=1.0, engine="typed")


def _read_images(kind: str, images: Dict[int, Optional[bytes]], ocr_fn: OcrFn, others: bool = False) -> List[SheetPart]:
    """Raises the last error if nothing could be read, unless there is something else (`others`: typed text)."""
    parts, error = [], None
    for number, image in images.items():
        try:
            if not image:
                raise ValueError(f"{kind.capitalize()} {number} of this sheet is damaged, too large or of a kind that is not read.")
            ocr = ocr_fn(image)
        except OCRUnavailableError:  # not about this page: the whole sheet is read again later
            raise
        except Exception as exc:
            logger.warning("Could not read %s %s of an answer sheet: %s", kind, number, type(exc).__name__)
            parts.append(SheetPart(number, kind, problems=["UNREADABLE"]))
            error = exc
            continue
        size, problems = _look_at(image, ocr)
        parts.append(SheetPart(number, kind, ocr, size, problems))
    if error and not others and all(part.ocr is None for part in parts):
        raise error
    return parts


def _look_at(image: bytes, ocr: OCRResult) -> Tuple[Optional[List[int]], List[str]]:
    try:
        pixels = decode_image(image)
    except ValueError:  # OCR read it, so its engine knows better; only the pixels cannot be judged
        return None, []
    height, width = (ocr.image if ocr.image is not None else pixels).shape[:2]
    problems = page_quality.problems(pixels, has_text=not ocr.is_empty)
    if page_quality.has_unread_ink(pixels, [line.bbox for line in ocr.lines], (width, height)):
        problems.append("INK_NOT_READ")
    if page_quality.is_sideways(ocr.lines):
        problems.append("SIDEWAYS")
    return [width, height], problems


_WORD = re.compile(r"[^\W\d_]{3,}")


def _different_text_layers(pdf: bytes, parts: List[SheetPart]) -> List[str]:
    """Pages whose text layer holds clearly more than what can be seen, for example hidden text. The layer is only compared."""
    try:
        layers = pdf_utils.pdf_text_layers(pdf)
    except ValueError as exc:
        logger.warning("The text layer of an answer sheet was not compared: %s", exc)
        return []
    flags = []
    for part, layer in zip(parts, layers):
        words = _WORD.findall(layer.casefold())
        seen = set(_WORD.findall(part.ocr.text.casefold())) if part.ocr else set()
        unread = sum(word not in seen for word in words)
        if unread >= policy.pdf_text_min_unread_words() and unread > policy.pdf_text_max_unread_share() * len(words):
            flags.append(f"PDF_TEXT_DIFFERS:{part.number}")
    return flags
