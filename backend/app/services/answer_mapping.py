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

Doubtful question numbers. Whether "2." starts answer 2 or is the second point of a list is decided for the whole sheet
(``question_numbers``). Where that stays unclear, the answers around it get the same capped confidence and so the same flag.

Text above the first question number of the first page is a heading, usually with the student's name. It is no part of an answer
and goes to no AI provider; it is kept in ``above_first_number`` and shown to faculty. A long one may be the start of an answer
whose number was not read: ANSWER_MAY_START_ABOVE.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from backend.app.services import question_numbers
from backend.app.services.ocr_service import OCRLine, OCRResult, group_rows
from backend.app.services.pipeline_service import build_answer_evidence
from backend.app.services.segmentation_service import (
    DOUBTFUL_MAPPING_CONFIDENCE, build_segments, normalize_question_id, normalized_ids)

# Same value segmentation gives an answer found without any marker: plausible, never a confident match.
MISSING_QUESTION_MAPPING_CONFIDENCE = DOUBTFUL_MAPPING_CONFIDENCE
MAX_HEADING_WORDS = 20


@dataclass
class MappedAnswer:
    """One detected answer. ``text`` joins the answer's pieces from every page with newlines."""
    question_id: str
    text: str
    ocr_confidence: float  # mean of the per-page evidence confidences
    mapping_confidence: float  # the weakest per-page mapping confidence
    regions: List[Dict] = field(default_factory=list)  # [{"page": n, "bbox": [x0, y0, x1, y1]}]
    flags: List[str] = field(default_factory=list)  # for faculty, beside the confidences


def _mid_row(lines: Sequence[OCRLine]) -> Set[int]:
    """The lines with other writing on their left: OCR often reads one written row as several boxes."""
    if not any(any(line.bbox) for line in lines):
        return set()
    first = {id(row[0]) for row in group_rows(list(lines))}
    return {i for i, line in enumerate(lines) if id(line) not in first}


class AnswerSheetMapper:
    """Accumulates answers page by page, in page order. Nothing is decided before the whole sheet is known: answers()."""

    def __init__(self, expected_question_ids: Optional[Sequence[str]]):
        self._expected = list(expected_question_ids or [])
        self._pages: List[Tuple[int, OCRResult]] = []
        self._parts: Dict[str, Dict] = {}
        self.above_first_number = ""  # known after answers()
        self._may_start_above: Optional[str] = None

    def add_page(self, page_no: int, ocr: OCRResult) -> None:
        self._pages.append((page_no, ocr))

    def _map(self) -> None:
        self._parts = {}
        expected = normalized_ids(self._expected)
        texts = [ocr.text.splitlines() for _, ocr in self._pages]
        found = question_numbers.decide(texts, expected, [
            _mid_row(ocr.lines) if len(ocr.lines) == len(lines) else set() for lines, (_, ocr) in zip(texts, self._pages)])
        going_on = None  # the answer that was open at the end of the page before: a page without any number goes on with it
        for i, (page_no, ocr) in enumerate(self._pages):
            segments = build_segments(texts[i], found.markers[i], found.replaced[i], found.doubtful, expected, going_on)
            if i == 0:
                self._take_heading(segments, found.markers[0])
            self._map_page(page_no, ocr, segments)
            if found.markers[i]:
                going_on = found.markers[i][-1][1]

    def _take_heading(self, seg_result, markers) -> None:
        self.above_first_number, self._may_start_above = seg_result.unassigned_preamble if markers else "", None
        if not self.above_first_number:
            return
        first = next(s for s in seg_result.segments if s.question_id == markers[0][1])
        first.text = first.text.removeprefix(self.above_first_number).strip()
        if len(self.above_first_number.split()) > MAX_HEADING_WORDS:
            self._may_start_above = normalize_question_id(first.question_id)

    def _map_page(self, page_no: int, ocr: OCRResult, seg_result) -> None:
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
        self._map()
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
                flags=["ANSWER_MAY_START_ABOVE"] if key == self._may_start_above else [],
            )
        return answers
