"""Question-wise segmentation of OCR'd answer-sheet text. Which numbers start an answer is decided in ``question_numbers``.

Pure, deterministic and dependency-free so it can be unit-tested without PaddleOCR or an LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from backend.app.services import question_numbers

_NUM = r"(?P<num>[0-9OoIl]{1,3})"
# sub-question: "(a)" / "(iv)" / "(A)" anywhere after number, or a bare letter
# glued to the number and followed by a separator/end, e.g. "Q1a." / "1b)" / "Q1(a)"
_SUB = r"(?:\s*\((?P<sub>[a-hA-H]|[ivxIVX]{1,4})\)|(?P<sub2>[a-hA-H])(?=\s*[\.\):\-–—]|$))?"
_SEP = r"\s*[\.\):\-–—]?\s*"

# Plausible, never a confident match: below the review threshold (policy.review_threshold).
DOUBTFUL_MAPPING_CONFIDENCE = 0.5

_DIGIT_FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})

_STANDALONE_NORM_RE = re.compile(
    rf"^\s*(?:Q|Que|Ques|Question|Qn|Qu|Ans|Answer|A)?\s*\.?\s*\(?{_NUM}{_SUB}\)?\s*[\.\):\-–—]?\s*$",
    re.I,
)


@dataclass
class Segment:
    question_id: str
    text: str
    start_line: int
    end_line: int
    marker_line: Optional[str] = None
    detected: bool = True
    # How sure segmentation is that `text` actually belongs to `question_id`,
    # independent of OCR/evaluator confidence (A7). 1.0: a real marker (e.g.
    # "Q1.") was matched. 0.5: no marker was found anywhere in the page and
    # this segment is the entire-text fallback assigned to the first expected
    # question -- plausible for a genuinely single-question/unmarked answer,
    # but never a confident match, so it must not be silently treated as one.
    # 0.0: an expected question was never found at all (`detected=False`).
    mapping_confidence: float = 1.0


@dataclass
class SegmentationResult:
    segments: List[Segment] = field(default_factory=list)
    unassigned_preamble: str = ""
    # Every accepted marker as (line index, question id), in reading order. Segments of one question are merged below;
    # these still say where each piece starts.
    markers: List[Tuple[int, str]] = field(default_factory=list)

    @property
    def question_ids(self) -> List[str]:
        return [s.question_id for s in self.segments]


def normalize_question_id(raw: str, sub: Optional[str] = None) -> str:
    """Normalize question ID string into canonical form (e.g. 'Q1', 'Q1a', 'Q10').

    Handles inputs such as:
    - 'Q1', 'q1', 'Ql', 'QI', 'Q 1', 'Question 1', 'Que 1', '1.', '1)', '(1)', '1:' -> 'Q1'
    - 'Q1(a)', 'Q1(A)', 'Q1a', 'q1a', '1(a)', '1(A)', '1a.' -> 'Q1a'
    - 'Q1(iv)', '1(iv)' -> 'Q1iv'
    """
    stripped = str(raw).strip()
    if not stripped:
        return "Q1"

    # If already a number/sub directly passed
    if sub is not None or stripped.isdigit():
        num = stripped.translate(_DIGIT_FIX)
        num = str(int(num)) if num.isdecimal() and len(num) < 10 else num
        qid = f"Q{num}"
        if sub:
            qid += sub.lower()
        return qid

    m = _STANDALONE_NORM_RE.match(stripped)
    if m:
        num = m.group("num").translate(_DIGIT_FIX)
        if num.isdigit() and 0 < int(num) <= 500:
            num = str(int(num))
            s = m.group("sub") or m.group("sub2")
            qid = f"Q{num}"
            if s:
                qid += s.lower()
            return qid

    # Fallback marker match
    marker = match_marker(stripped)
    if marker:
        return marker[0]

    # Clean non-alphanumeric except simple prefix
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", stripped)
    if cleaned:
        if not cleaned.upper().startswith("Q"):
            cleaned = f"Q{cleaned}"
        else:
            cleaned = f"Q{cleaned[1:]}"
        return cleaned

    return "Q1"


# Alias for backwards compatibility
normalise_question_id = normalize_question_id


def match_marker(line: str):
    """Return ``(question_id, rest_of_line)`` if ``line``, looked at alone, starts with a marker."""
    number = question_numbers.read(line)
    return (normalize_question_id(str(number.num), number.part), number.rest) if number else None


def segment_answers(
    text: str,
    expected_question_ids: Optional[Sequence[str]] = None,
) -> SegmentationResult:
    """Split OCR text into per-question segments.

    - Which lines start an answer is decided by ``question_numbers``. A segment whose start or end is in doubt gets
      ``mapping_confidence`` ``DOUBTFUL_MAPPING_CONFIDENCE``.
    - Text before the first marker is kept as ``unassigned_preamble`` and also
      prepended to the first segment.
    - If no markers are found the whole text becomes one segment with ``detected=True``.
      Its id is the first ``expected_question_ids`` entry if given, else ``Q1``.
    - If ``expected_question_ids`` is provided, any expected id that was not
      detected is appended as an empty, ``detected=False`` segment so every
      question is evaluated (and scored 0 / flagged) rather than skipped.
    """
    lines = text.splitlines()
    expected = normalized_ids(expected_question_ids)
    decision = question_numbers.decide([lines], expected)
    return build_segments(lines, decision.markers[0], decision.replaced[0], decision.doubtful, expected)


def normalized_ids(question_ids: Optional[Sequence[str]]) -> Optional[List[str]]:
    return [normalize_question_id(qid) for qid in question_ids] if question_ids else None


def build_segments(lines: Sequence[str], markers: Sequence[Tuple[int, str, str]], replaced: Dict[int, str],
                   doubtful: Set[str], expected: Optional[List[str]], unmarked: Optional[str] = None) -> SegmentationResult:
    """The segments of one page, as `question_numbers.Decision` describes it. `unmarked`: the question that a page without
    any marker goes to; default: the first one expected."""
    result = SegmentationResult(markers=[(at, qid) for at, qid, _ in markers])
    first = markers[0][0] if markers else len(lines)
    result.unassigned_preamble = "\n".join(line for line in lines[:first] if line.strip()).strip()
    ends = [at for at, _, _ in markers[1:]] + [len(lines)]
    for (at, qid, rest), end in zip(markers, ends):
        body = [rest] + [replaced.get(i, lines[i]) for i in range(at + 1, end)]
        result.segments.append(Segment(
            question_id=qid, text="\n".join(line for line in body if line.strip()).strip(), start_line=at, end_line=end - 1,
            marker_line=lines[at].strip(), mapping_confidence=DOUBTFUL_MAPPING_CONFIDENCE if qid in doubtful else 1.0))

    if not result.segments:
        if result.unassigned_preamble:
            result.segments.append(Segment(
                question_id=unmarked or (expected[0] if expected else "Q1"), text=result.unassigned_preamble, start_line=0,
                end_line=max(0, len(lines) - 1), mapping_confidence=DOUBTFUL_MAPPING_CONFIDENCE))
            result.unassigned_preamble = ""
    elif result.unassigned_preamble:
        result.segments[0].text = (result.unassigned_preamble + "\n" + result.segments[0].text).strip()

    # merge duplicate ids (e.g. answer continued later on the page)
    result.segments = _merge_duplicates(result.segments)
    if expected:
        present = {s.question_id.lower() for s in result.segments}
        result.segments += [Segment(question_id=qid, text="", start_line=-1, end_line=-1, detected=False, mapping_confidence=0.0)
                            for qid in dict.fromkeys(expected) if qid.lower() not in present]
        order = {q.lower(): i for i, q in enumerate(expected)}
        result.segments.sort(key=lambda s: order.get(s.question_id.lower(), len(order)))
    return result


def _merge_duplicates(segments: Iterable[Segment]) -> List[Segment]:
    merged: dict[str, Segment] = {}
    for seg in segments:
        key = seg.question_id.lower()
        if key in merged:
            prev = merged[key]
            prev.text = (prev.text + "\n" + seg.text).strip()
            prev.end_line = max(prev.end_line, seg.end_line)
            prev.detected = prev.detected or seg.detected
            prev.mapping_confidence = min(prev.mapping_confidence, seg.mapping_confidence)
        else:
            merged[key] = seg
    return list(merged.values())

