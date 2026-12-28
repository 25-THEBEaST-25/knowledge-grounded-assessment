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

Where an answer is on the sheet. Each region says on which page (or in which picture of a DOCX sheet) text of the answer
was read. Its ``bands`` are the strips of that page which belong to this answer and to nothing else: from its marker down
to the next marker, or to the end of the page. visual_evaluator.answer_images sends only these strips to the AI provider,
so ``bands`` is None whenever they are uncertain: another answer's writing reaches into the strip, the page has no marker,
the answer may go on at the top of the next page, before the first marker there, or the number of another question was found
nowhere on the sheet (its answer may then stand inside any strip).
"""
from dataclasses import dataclass, field
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

from backend.app.services.ocr_service import OCRLine, OCRResult, union_bbox
from backend.app.services.pipeline_service import build_answer_evidence
from backend.app.services.segmentation_service import SegmentationResult, normalize_question_id, segment_answers

# Same value segmentation gives an answer found without any marker: plausible, never a confident match.
MISSING_QUESTION_MAPPING_CONFIDENCE = 0.5
# Boxes around handwriting reach a little into the next line: up to this share of the page's usual line height is accepted.
MAX_LINE_OVERLAP = 0.34


@dataclass
class MappedAnswer:
    """One detected answer. ``text`` joins the answer's pieces from every page with newlines."""
    question_id: str
    text: str
    ocr_confidence: float  # mean of the per-page evidence confidences
    mapping_confidence: float  # the weakest per-page mapping confidence
    # {"page": n, "bbox": [x0, y0, x1, y1], "size": [w, h] of the image the box is measured in, "bands": [[y0, y1]] | None,
    # "then": pages where the answer goes on if anything is drawn there}. In a DOCX: "picture": n, or only "typed": True.
    regions: List[Dict] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)  # review reasons of this answer only


@dataclass
class DocumentPart:
    """Consecutive typed text of a DOCX sheet, or one picture in it (numbered from 1). ``ocr`` is None if it was not read."""
    ocr: Optional[OCRResult]
    picture: Optional[int] = None
    size: Optional[List[int]] = None


def _bands(markers: List[Tuple[int, str]], lines: Sequence[OCRLine], height: int) -> Dict[str, Optional[List[List[int]]]]:
    """Per question id, the strips of one page that hold its answer and nothing else, or None if that is uncertain."""
    out: Dict[str, Optional[List[List[int]]]] = {}
    allowed = MAX_LINE_OVERLAP * median(max(1, line.bbox[3] - line.bbox[1]) for line in lines)
    ends = [start for start, _ in markers[1:]] + [len(lines)]
    spans = [(normalize_question_id(qid), start, end) for (start, qid), end in zip(markers, ends)]
    tops = [min((line.bbox[1] for line in lines[start:end]), default=height) for _, start, end in spans]
    for i, (key, start, end) in enumerate(spans):
        top, bottom = max(0, tops[i]), min(height, tops[i + 1] if i + 1 < len(spans) else height)
        clean = (top < bottom and all(line.bbox[3] - bottom <= allowed for line in lines[start:end])
                 and all(min(bottom, line.bbox[3]) - max(top, line.bbox[1]) <= allowed for line in [*lines[:start], *lines[end:]]))
        if not clean or out.get(key, []) is None:
            out[key] = None
        else:
            out.setdefault(key, []).append([top, bottom])
    return out


class AnswerSheetMapper:
    """Accumulates answers page by page, in page order."""

    def __init__(self, expected_question_ids: Optional[Sequence[str]]):
        self._expected = list(expected_question_ids or [])
        self._parts: Dict[str, Dict] = {}
        self._numbers: set = set()  # the questions whose number was found, with or without text after it
        self._open: Optional[str] = None  # the answer that was last on the page before
        self.unplaced_pictures: List[int] = []  # pictures of a DOCX sheet that come before any question number

    def _part(self, key: str) -> Dict:
        return self._parts.setdefault(key, {"texts": [], "ocr": [], "mapping": [], "regions": [], "detected": False,
                                            "flags": []})

    def _add(self, key: str, seg, ev, ocr: OCRResult, regions: List[Dict]) -> None:
        a = self._part(key)
        if seg.detected and seg.text.strip():
            a["detected"] = True
            a["texts"].append(seg.text.strip())
            a["ocr"].append(ev.ocr_confidence if ev else ocr.mean_confidence)
            a["mapping"].append(seg.mapping_confidence)
        # A marker with nothing readable after it is still where a drawing may be.
        if seg.detected:
            a["regions"] += regions

    def add_page(self, page_no: int, ocr: OCRResult, size: Optional[List[int]] = None) -> None:
        """`size`: width and height of the image the OCR boxes are measured in. Without it no strip is recorded."""
        seg_result = segment_answers(ocr.text, expected_question_ids=self._expected)
        evidence = build_answer_evidence(seg_result.segments, ocr)
        self._numbers |= {normalize_question_id(qid) for _, qid in seg_result.markers}
        bands = _bands(seg_result.markers, ocr.lines, size[1]) if size and seg_result.markers else {}
        self._continue_from_previous_page(page_no, seg_result, ocr, size)
        for seg in seg_result.segments:
            key = normalize_question_id(seg.question_id)
            ev = evidence.get(key.lower())
            region = {"page": page_no, "bbox": ev.bbox} if ev and ev.bbox else None
            if region and size:
                region.update(size=list(size), bands=bands.get(key))
            self._add(key, seg, ev, ocr, [region] if region else [])

    def _continue_from_previous_page(self, page_no: int, seg: SegmentationResult, ocr: OCRResult, size) -> None:
        """Text above the first marker of a later page may still belong to the answer before it. It is not moved: both
        answers are flagged. A drawing there has no text, so visual_evaluator looks at the pixels ("then")."""
        first_line = seg.markers[0][0] if seg.markers else len(ocr.lines)
        loose = any(line.strip() for line in ocr.text.splitlines()[:first_line])
        if page_no > 1 and loose:
            got_it = seg.markers[0][1] if seg.markers else next((s.question_id for s in seg.segments if s.detected), None)
            for key in {self._open, got_it and normalize_question_id(got_it)} - {None}:
                self._part(key)["flags"].append(f"PAGE_STARTS_UNMARKED:{page_no}")
        if self._open:
            if loose or not size:
                self._uncertain(self._open)
            else:
                until = min((line.bbox[1] for line in ocr.lines), default=size[1])
                for region in self._parts[self._open]["regions"][-1:]:
                    region.setdefault("then", []).append({"page": page_no, "size": list(size), "until": until})
        if seg.markers:
            self._open = normalize_question_id(seg.markers[-1][1])

    def _uncertain(self, key: str) -> None:
        for region in self._part(key)["regions"]:
            if "bands" in region:
                region["bands"] = None

    def add_unread_page(self) -> None:
        """A page that could not be read: the answer before it may go on there."""
        if self._open:
            self._uncertain(self._open)

    def add_document(self, parts: Sequence[DocumentPart]) -> None:
        """A whole DOCX sheet. It has no pages: text and pictures follow each other, so an answer goes on until the next
        marker, whether that is typed or in a picture."""
        lines = [line for part in parts if part.ocr for line in part.ocr.lines]
        whole = OCRResult(text="\n".join(line.text for line in lines), lines=lines,
                          mean_confidence=sum(line.confidence for line in lines) / len(lines) if lines else 0.0)
        seg_result = segment_answers(whole.text, expected_question_ids=self._expected)
        evidence = build_answer_evidence(seg_result.segments, whole)
        self._numbers |= {normalize_question_id(qid) for _, qid in seg_result.markers}
        regions = self._document_regions(parts, [(at, normalize_question_id(qid)) for at, qid in seg_result.markers])
        for seg in seg_result.segments:
            key = normalize_question_id(seg.question_id)
            self._add(key, seg, evidence.get(key.lower()), whole, regions.get(key, []))

    def _document_regions(self, parts: Sequence[DocumentPart], markers: List[Tuple[int, str]]) -> Dict[str, List[Dict]]:
        regions: Dict[str, List[Dict]] = {}
        at, owner, owner_typed = 0, None, False
        for part in parts:
            lines = part.ocr.lines if part.ocr else []
            here = [(line - at, key) for line, key in markers if at <= line < at + len(lines)]
            starts_loose = not here or here[0][0] > 0
            if part.picture is None:
                for key in ([owner] if starts_loose and owner else []) + [key for _, key in here]:
                    if {"typed": True} not in regions.setdefault(key, []):
                        regions[key].append({"typed": True})
            else:
                if starts_loose and owner is None:
                    self.unplaced_pictures.append(part.picture)
                found = _bands(here, lines, part.size[1]) if part.size and here else {}
                if starts_loose and owner:
                    # Whole pictures only, and only below a typed marker: a photo of a page may start with a name.
                    whole = part.size and part.ocr and not here and owner_typed
                    found[owner] = [[0, part.size[1]]] if whole else None
                for key, bands in found.items():
                    own = [line.bbox for i, line in enumerate(lines)
                           if key == next((k for start, k in reversed(here) if start <= i), owner)]
                    regions.setdefault(key, []).append({"picture": part.picture, "bbox": union_bbox(own), "size": part.size,
                                                        "bands": bands})
            if here:
                owner, owner_typed = here[-1][1], part.picture is None
            at += len(lines)
        return regions

    def regions_without_text(self, key: str) -> List[Dict]:
        """Where the question number was found although no text of an answer was: there may be a drawing. Call answers() first."""
        a = self._parts.get(key)
        return a["regions"] if a and not a["detected"] else []

    def answers(self) -> Dict[str, MappedAnswer]:
        """Detected answers keyed by normalized question id (e.g. ``Q1a``); undetected ones are absent.
        Called once every page has been added: the missing-question cap is decided for the whole sheet,
        so an answer whose marker is on a later page is not mistaken for a missing one."""
        detected = {key for key, a in self._parts.items() if a["detected"]}
        missing = [qid for qid in (normalize_question_id(q) for q in self._expected) if qid not in detected]
        if {normalize_question_id(q) for q in self._expected} - self._numbers:
            for key in self._parts:
                self._uncertain(key)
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
                flags=list(dict.fromkeys(a["flags"])),
            )
        return answers
