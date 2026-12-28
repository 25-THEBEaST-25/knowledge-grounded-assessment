"""Faculty material ingestion (B1/B2): turn an uploaded question-paper or
model-answer document into structured, question-wise content faculty can
review and edit, instead of manually typing every question and model answer.

Pipeline:
    uploaded document -> file validation -> text extraction
    -> question detection/segmentation (reuses segmentation_service's
       existing Q1/Q.1/Question 1/... detector, already proven against
       handwritten OCR text -- a second parser is not needed)
    -> best-effort marks extraction -> structured, faculty-reviewable result

This is a stateless transform, not a persistence layer: materials_service stores
what the assessment workflow uses, and the older /materials endpoints keep
theirs in knowledge_repository.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.app.services import document_sandbox, docx_utils, pdf_utils
from backend.app.services.segmentation_service import segment_answers

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx", ".png", ".jpg", ".jpeg"}
SUPPORTED_KINDS = {
    "question_paper",
    "model_answer",
    "rubric",
    "reference",
    "notes",
    "lecture_notes",
    "pyq",
}


class UnsupportedDocumentError(ValueError):
    """Raised for an unsupported file type, or a corrupt/unreadable/empty document."""


@dataclass
class IngestedQuestion:
    question_id: str
    question_text: str  # populated for kind="question_paper" or "pyq"; blank for "model_answer"
    model_answer: str  # populated for kind="model_answer"; blank for "question_paper"
    max_score: Optional[float]
    source: str
    mapping_confidence: float  # from Segment.mapping_confidence -- see segmentation_service
    detected: bool


@dataclass
class IngestionResult:
    questions: List[IngestedQuestion]
    raw_text_preview: str  # first 2000 chars, so faculty can sanity-check extraction quality
    extraction_engine: str
    rubric_criteria: Optional[Dict[str, List[Dict[str, Any]]]] = None
    document_type: str = "question_paper"
    sections_preview: Optional[List[str]] = None
    problems: List[str] = field(default_factory=list)  # what could not be read


class ExtractedText(str):
    """The text of a document, and in `problems` what faculty must know about how it was read: every page, picture or
    passage that is not in the text is named there."""
    problems: Tuple[str, ...] = ()

    @classmethod
    def of(cls, text: str, problems: Sequence[str] = ()) -> "ExtractedText":
        out = cls(text)
        out.problems = tuple(problems)
        return out


_DOCX_NOTES = {
    "HIDDEN_TEXT": "Hidden or invisible text was left out.",
    "DELETED_TEXT": "Text deleted with tracked changes was left out.",
    "COMMENTS": "Comments were left out.",
    "AUTO_NUMBERS": "Automatic list numbers are not part of the text. Type question numbers by hand if any are missing.",
    "PARTS_NOT_READ": "Equations, shapes, charts, symbols or footnotes were not read.",
    "STRUCK_TEXT": "Crossed-out text was left out.",
    "HEADER": "Page headers and footers were not read, and one of them holds more than a name.",
    "TOO_MANY_PICTURES": f"Only the first {docx_utils.MAX_PICTURES} pictures were read.",
}
# Scanned material is read one file at a time, whatever its assessment: PaddleOCR gives no promise about parallel use.
# Nobody waits here with a database lock: uploads and approvals read their files before they take the assessment row.
_scan_lock = threading.Lock()


def read_scans(images: Dict[int, Optional[bytes]], what: str) -> Tuple[Dict[int, str], List[str]]:
    """OCR of the numbered pages or pictures ("Page"/"Picture"): their texts, and a sentence for each one without text. One
    that fails does not stop the others. Raises OCRUnavailableError if there is no OCR engine."""
    from backend.app.services.ocr_service import OCRUnavailableError, extract_text
    texts, problems = {}, []
    with _scan_lock:
        for number, image in images.items():
            try:
                texts[number] = extract_text(image).text if image else None
            except OCRUnavailableError:
                raise
            except Exception:  # may contain server paths: only logged
                logger.exception("OCR failed on %s %s of a document", what.lower(), number)
                texts[number] = None
            if texts[number] is None:
                problems.append(f"{what} {number} could not be read.")
            elif not texts[number].strip():
                problems.append(f"{what} {number} has no readable text.")
    return {number: text or "" for number, text in texts.items()}, problems


def _extract_txt(content: bytes) -> str:
    return content.decode("utf-8", errors="replace")


def _extract_pdf(content: bytes) -> str:
    try:
        layers = pdf_utils.pdf_text_layers(content)
    except document_sandbox.DocumentTooComplexError as exc:
        raise UnsupportedDocumentError(str(exc)) from exc
    except Exception:
        layers = []
    if any(text.strip() for text in layers):
        return _with_scanned_pages(content, layers)

    # Fallback to OCR for scanned / image-only PDFs
    try:
        pages = pdf_utils.render_pdf_pages(content)
        texts, problems = read_scans(dict(enumerate(pages, start=1)), "Page")
        ocr_text = "\n".join(texts.values())
        if ocr_text.strip():
            return ExtractedText.of(ocr_text, problems)
    except document_sandbox.DocumentTooComplexError as exc:
        raise UnsupportedDocumentError(str(exc)) from exc
    except Exception as exc:
        raise UnsupportedDocumentError(
            "Could not read this PDF -- it may be corrupt, password-protected, or scanned "
            "images without a text layer."
        ) from exc

    raise UnsupportedDocumentError(
        "Could not read this PDF -- it may be corrupt, password-protected, or scanned "
        "images without a text layer (image-only PDFs are not OCR'd by this endpoint)."
    )


def _with_scanned_pages(content: bytes, layers: List[str]) -> ExtractedText:
    """A PDF of which some pages have a text layer: OCR reads the others. Nothing that fails here loses the typed pages, and
    every page without text is named."""
    from backend.app.services.ocr_service import OCRUnavailableError
    empty = [number for number, text in enumerate(layers, start=1) if not text.strip()]
    wanted, problems = empty[:pdf_utils.MAX_PAGES], []
    if len(empty) > len(wanted):
        problems.append(f"Only the first {len(wanted)} of {len(empty)} pages without a text layer were read.")
    texts: Dict[int, str] = {}
    if wanted:
        try:
            texts, unread = read_scans(dict(zip(wanted, pdf_utils.render_pdf_pages(content, only=wanted))), "Page")
        except (ValueError, OCRUnavailableError) as exc:
            unread = [f"Not read, because they have no text layer: page {', '.join(map(str, wanted))}. {exc}"]
        problems = unread + problems
    return ExtractedText.of("\n".join(texts.get(number, text) for number, text in enumerate(layers, start=1)), problems)


def _extract_docx(content: bytes) -> str:
    from backend.app.services.ocr_service import OCRUnavailableError
    try:
        document = docx_utils.read(content)
    except ValueError as exc:  # its messages are written for the user
        raise UnsupportedDocumentError(str(exc)) from exc
    pictures = {part.picture: part.image for part in document.parts if part.picture}
    problems = [_DOCX_NOTES[note] for note in document.notes]
    texts: Dict[int, str] = {}
    try:
        texts, unread = read_scans(pictures, "Picture")
        problems = unread + problems
    except OCRUnavailableError as exc:
        if not any(part.text.strip() for part in document.parts):
            raise UnsupportedDocumentError(f"Could not read the pictures of this DOCX file: {exc}") from exc
        problems.insert(0, f"The pictures ({len(pictures)}) were not read. {exc}")
    return ExtractedText.of("\n".join(texts.get(part.picture, "") if part.picture else part.text for part in document.parts),
                            problems)


def _extract_image(content: bytes) -> str:
    from backend.app.services.ocr_service import InvalidImageError, OCRUnavailableError, extract_text

    try:
        res = extract_text(content)
    except (InvalidImageError, OCRUnavailableError) as exc:  # messages written for the user
        raise UnsupportedDocumentError(f"Could not read image document: {exc}") from exc
    except Exception as exc:  # anything else may contain server paths; the router does not log this error type
        logger.exception("OCR failed on an image document")
        raise UnsupportedDocumentError("Could not read image document.") from exc
    if res.text.strip():
        return res.text
    raise UnsupportedDocumentError("No text found in image document.")


_EXTRACTORS = {
    ".txt": _extract_txt,
    ".pdf": _extract_pdf,
    ".docx": _extract_docx,
    ".png": _extract_image,
    ".jpg": _extract_image,
    ".jpeg": _extract_image,
}


def _extension(filename: str) -> str:
    idx = filename.rfind(".")
    return filename[idx:].lower() if idx >= 0 else ""


def extract_text_from_document(filename: str, content: bytes) -> ExtractedText:
    if not content:
        raise UnsupportedDocumentError("Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise UnsupportedDocumentError("File exceeds the 15 MB upload limit.")
    ext = _extension(filename)
    extractor = _EXTRACTORS.get(ext)
    if extractor is None:
        raise UnsupportedDocumentError(
            f"Unsupported file type '{ext or filename}'. Supported: "
            f"{', '.join(sorted(SUPPORTED_EXTENSIONS))}."
        )
    extracted = extractor(content)
    text = extracted.replace("\x00", "")  # PostgreSQL text cannot contain NUL
    if not text.strip():
        raise UnsupportedDocumentError("No extractable text was found in this document.")
    return ExtractedText.of(text, getattr(extracted, "problems", ()))


_MARKS_RE = re.compile(
    r"[\[\(]\s*(?P<m1>\d{1,3})\s*(?:marks?|m)\s*[\]\)]"
    r"|(?:max(?:imum)?\s*)?marks?\s*[:\-]?\s*(?P<m2>\d{1,3})\b",
    re.I,
)

_CRIT_MARKS = re.compile(
    r"[\[\(]\s*(\d+(?:\.\d+)?)\s*(?:marks?|m)?\s*[\]\)]|(?<!\d)(\d+(?:\.\d+)?)\s*(?:marks?|m)\b|[-–:]\s*(\d+(?:\.\d+)?)\s*$",
    re.I,
)


def _extract_marks(text: str) -> Optional[float]:
    match = _MARKS_RE.search(text)
    if not match:
        return None
    raw = match.group("m1") or match.group("m2")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def parse_rubric_text(text: str) -> Dict[str, List[Dict[str, Any]]]:
    """Parse rubric criteria per question header (e.g. 'Q1' / 'Question 1')."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for seg in segment_answers(text).segments:
        crits = []
        for line in seg.text.splitlines():
            clean = line.strip(" \t•*-–")
            partial = bool(re.search(r"(?i)\(partial credit\)", clean))
            clean = re.sub(r"(?i)(?<!\s)\s*\(partial credit\)", "", clean)
            mt = _CRIT_MARKS.search(clean)
            if not mt or not clean:
                continue
            marks = float(next(g for g in mt.groups() if g))
            if marks <= 0:
                continue
            desc = clean[: mt.start()].strip(" :-–()[]") or clean
            if len(desc) < 3 or re.fullmatch(r"(?i)(total|max(imum)?)[^a-z]*marks?.*", desc):
                continue
            crits.append({"description": desc, "max_marks": marks, "partial_credit": partial})
        if crits:
            out[seg.question_id] = crits
    return out


def ingest_document(filename: str, content: bytes, kind: str) -> IngestionResult:
    """Ingest academic resources: question papers, model answers, rubrics,
    notes, reference material, or previous year question papers (PYQs)."""
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"Unknown ingestion kind: {kind!r}")

    text = extract_text_from_document(filename, content)
    segmentation = segment_answers(text)

    rubric_criteria = None
    sections_preview = None

    if kind in ("question_paper", "pyq"):
        questions = [
            IngestedQuestion(
                question_id=seg.question_id,
                question_text=seg.text,
                model_answer="",
                max_score=_extract_marks(seg.marker_line or "") or _extract_marks(seg.text),
                source=filename,
                mapping_confidence=seg.mapping_confidence,
                detected=seg.detected,
            )
            for seg in segmentation.segments
            if seg.text.strip()
        ]
    elif kind == "model_answer":
        questions = [
            IngestedQuestion(
                question_id=seg.question_id,
                question_text="",
                model_answer=seg.text,
                max_score=_extract_marks(seg.marker_line or "") or _extract_marks(seg.text),
                source=filename,
                mapping_confidence=seg.mapping_confidence,
                detected=seg.detected,
            )
            for seg in segmentation.segments
            if seg.text.strip()
        ]
    elif kind == "rubric":
        rubric_criteria = parse_rubric_text(text)
        questions = [
            IngestedQuestion(
                question_id=seg.question_id,
                question_text="",
                model_answer=seg.text,
                max_score=sum(c["max_marks"] for c in rubric_criteria.get(seg.question_id, []))
                or _extract_marks(seg.text),
                source=filename,
                mapping_confidence=seg.mapping_confidence,
                detected=seg.detected,
            )
            for seg in segmentation.segments
            if seg.text.strip()
        ]
    elif kind in ("reference", "notes", "lecture_notes"):
        raw_sections = [p.strip() for p in text.split("\n\n") if p.strip()]
        sections_preview = raw_sections[:10]
        questions = [
            IngestedQuestion(
                question_id=f"Sec{idx + 1}",
                question_text="",
                model_answer=sec[:300],
                max_score=None,
                source=filename,
                mapping_confidence=1.0,
                detected=True,
            )
            for idx, sec in enumerate(raw_sections[:5])
        ]
    else:
        questions = []

    return IngestionResult(
        questions=questions,
        raw_text_preview=text[:2000],
        extraction_engine=_extension(filename).lstrip("."),
        rubric_criteria=rubric_criteria,
        document_type=kind,
        sections_preview=sections_preview,
        problems=list(getattr(text, "problems", ())),
    )

