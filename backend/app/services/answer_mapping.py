"""Question-wise answer mapping for a (possibly multi-page) answer sheet.

Pure and database-free: feed it each page's OCR result in page order and it segments the page text
(``segmentation_service``), attaches per-answer OCR evidence (``pipeline_service``) and merges the
pieces of each answer across pages. ``submission_service.run_claimed_processing`` stores the result
as ``StudentResponse`` rows; the handwriting benchmark (``backend/benchmarks/handwriting``) scores the
same result against ground truth, so the benchmark measures exactly what production extracts.

Missing question markers. Segmentation splits the text at markers such as "Q2.". When a marker is not
read (faint ink, an OCR error, a student who forgot it), that answer's text stays inside whichever answer
precedes it, and the question itself is reported as not found. The text alone cannot tell this apart
from a question the student skipped, nor show where the absorbed answer begins, so nothing is moved or
split. Instead, whenever an expected question is not found anywhere on the sheet, every detected answer
on that sheet gets ``mapping_confidence`` capped at ``MISSING_QUESTION_MAPPING_CONFIDENCE``. That is
below the review threshold, so each one is flagged UNCERTAIN_QUESTION_MAPPING for faculty to check
instead of being trusted. Marks are not affected; only review flags and confidence bands are.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from backend.app.services.ocr_service import OCRResult
from backend.app.services.pipeline_service import build_answer_evidence
from backend.app.services.segmentation_service import normalize_question_id, segment_answers

# Same value segmentation gives an answer found without any marker: plausible, never a confident match.
MISSING_QUESTION_MAPPING_CONFIDENCE = 0.5


@dataclass
class MappedAnswer:
    """One detected answer. ``text`` joins the answer's pieces from every page with newlines."""
    question_id: str
    text: str
    ocr_confidence: float  # mean of the per-page evidence confidences
    mapping_confidence: float  # the weakest per-page mapping confidence
    regions: List[Dict] = field(default_factory=list)  # [{"page": n, "bbox": [x0, y0, x1, y1]}]


class AnswerSheetMapper:
    """Accumulates answers page by page, so a long PDF never holds every page's OCR at once."""

    def __init__(self, expected_question_ids: Optional[Sequence[str]]):
        self._expected = list(expected_question_ids or [])
        self._parts: Dict[str, Dict] = {}

    def add_page(self, page_no: int, ocr: OCRResult) -> None:
        seg_result = segment_answers(ocr.text, expected_question_ids=self._expected)
        evidence = build_answer_evidence(seg_result.segments, ocr)
        for seg in seg_result.segments:
            key = normalize_question_id(seg.question_id)
            ev = evidence.get(key.lower())
            a = self._parts.setdefault(key, {"texts": [], "ocr": [], "mapping": [], "regions": [], "detected": False})
            if seg.detected and seg.text.strip():
                a["detected"] = True
                a["texts"].append(seg.text.strip())
                a["ocr"].append(ev.ocr_confidence if ev else ocr.mean_confidence)
                a["mapping"].append(seg.mapping_confidence)
                if ev and ev.bbox:
                    a["regions"].append({"page": page_no, "bbox": ev.bbox})

    def answers(self) -> Dict[str, MappedAnswer]:
        """Detected answers keyed by normalized question id (e.g. ``Q1a``); undetected ones are absent.
        Called once every page has been added: the missing-question cap is decided for the whole sheet,
        so an answer whose marker is on a later page is not mistaken for a missing one."""
        detected = {key for key, a in self._parts.items() if a["detected"]}
        missing = [qid for qid in (normalize_question_id(q) for q in self._expected) if qid not in detected]
        answers = {}
        for key in (k for k in self._parts if k in detected):
            a = self._parts[key]
            mapping = round(min(a["mapping"]), 4)
            if missing:
                mapping = min(mapping, MISSING_QUESTION_MAPPING_CONFIDENCE)
            answers[key] = MappedAnswer(
                question_id=key,
                text="\n".join(a["texts"]),
                ocr_confidence=round(sum(a["ocr"]) / len(a["ocr"]), 4),
                mapping_confidence=mapping,
                regions=a["regions"],
            )
        return answers
