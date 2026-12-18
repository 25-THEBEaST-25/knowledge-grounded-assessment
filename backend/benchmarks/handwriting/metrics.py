"""Text-comparison metrics for the handwriting benchmark. Pure functions, no dependencies.

Two normalizations are applied before comparing (see docs/handwriting-validation.md):

- ``strict``: Unicode NFC, then every run of whitespace (spaces, tabs, line breaks) becomes one
  space and the ends are trimmed. Case and punctuation count.
- ``normalized`` (the headline figures): Unicode NFKC, case folded, every punctuation character
  (Unicode category P*) removed, then whitespace collapsed as in ``strict``.

CER = character edit distance / reference characters; WER = word edit distance / reference words.
Edit distance is Levenshtein (insertions, deletions and substitutions each cost 1), so CER and WER
can exceed 1.0 when the OCR output is much longer than the reference.
"""
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

NORMALIZATIONS = ("strict", "normalized")


def _collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def normalize(text: str, mode: str = "normalized") -> str:
    if mode == "strict":
        return _collapse_whitespace(unicodedata.normalize("NFC", text))
    if mode == "normalized":
        folded = unicodedata.normalize("NFKC", text).casefold()
        no_punct = "".join(ch for ch in folded if not unicodedata.category(ch).startswith("P"))
        return _collapse_whitespace(no_punct)
    raise ValueError(f"unknown normalization {mode!r}; expected one of {NORMALIZATIONS}")


def edit_distance(ref: Sequence, hyp: Sequence) -> int:
    """Levenshtein distance between two sequences (strings, or lists of words)."""
    if len(ref) < len(hyp):
        ref, hyp = hyp, ref
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        current = [i]
        for j, h in enumerate(hyp, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1]


@dataclass
class ErrorCounts:
    """Edits and reference length; summed across pages and samples for corpus-level rates."""
    edits: int
    ref_len: int

    @property
    def rate(self) -> Optional[float]:
        """None when the reference is empty: a rate over nothing is undefined, never 0."""
        return self.edits / self.ref_len if self.ref_len else None


def char_errors(ref: str, hyp: str, mode: str = "normalized") -> ErrorCounts:
    r, h = normalize(ref, mode), normalize(hyp, mode)
    return ErrorCounts(edit_distance(r, h), len(r))


def word_errors(ref: str, hyp: str, mode: str = "normalized") -> ErrorCounts:
    r, h = normalize(ref, mode).split(), normalize(hyp, mode).split()
    return ErrorCounts(edit_distance(r, h), len(r))


def cer(ref: str, hyp: str, mode: str = "normalized") -> Optional[float]:
    return char_errors(ref, hyp, mode).rate


def wer(ref: str, hyp: str, mode: str = "normalized") -> Optional[float]:
    return word_errors(ref, hyp, mode).rate


@dataclass
class LineMatch:
    matched: int  # expected lines that some OCR row reproduces exactly (each row used once)
    expected: int
    ocr_rows: int

    @property
    def accuracy(self) -> Optional[float]:
        return self.matched / self.expected if self.expected else None


def match_lines(expected: Sequence[str], ocr_rows: Sequence[str], mode: str = "normalized") -> LineMatch:
    """Exact line-level matching after normalization. Order is ignored here (CER/WER already
    penalise reading-order mistakes); blank lines are dropped on both sides."""
    exp = [normalize(line, mode) for line in expected]
    exp = [line for line in exp if line]
    rows = [normalize(row, mode) for row in ocr_rows]
    rows = [row for row in rows if row]
    available = Counter(rows)
    matched = 0
    for line in exp:
        if available[line] > 0:
            available[line] -= 1
            matched += 1
    return LineMatch(matched=matched, expected=len(exp), ocr_rows=len(rows))


@dataclass
class MappingJudgement:
    question_id: str
    correct: bool
    reason: str  # see judge_mapping


def judge_mapping(expected: Dict[str, str], mapped: Dict[str, Optional[str]]) -> List[MappingJudgement]:
    """Judge, per expected question, whether the pipeline put the right text under it.

    ``expected``: question id -> faculty transcription of that answer ("" = not answered).
    ``mapped``: question id -> text the pipeline assigned, or None when it detected no answer.

    - not answered, none detected           -> correct ("correctly_absent")
    - not answered, something detected      -> wrong   ("spurious_answer")
    - answered, none detected               -> wrong   ("missed_answer")
    - answered and detected, but the text also holds most of another answer -> wrong ("absorbed_<id>").
      This is what a lost marker produces: the unmarked answer stays inside the one before it. Test:
      the mapped text is closer (in character edits) to this transcription joined with the other
      answer's, in either order, than to this transcription alone; roughly, more than half of the
      other answer is present.
    - otherwise correct only if the mapped text is strictly closer (normalized CER) to this question's
      transcription than to every other answered question's ("nearest_reference"); else wrong
      ("closer_to_<id>", or "ambiguous_tie" when two references are equally close).
    """
    references = {qid: text for qid, text in expected.items() if normalize(text)}
    judgements = []
    for qid, ref in expected.items():
        hyp = mapped.get(qid)
        detected = hyp is not None and bool(normalize(hyp))
        if not normalize(ref):
            judgements.append(MappingJudgement(qid, not detected, "spurious_answer" if detected else "correctly_absent"))
            continue
        if not detected:
            judgements.append(MappingJudgement(qid, False, "missed_answer"))
            continue
        absorbed = _absorbed(qid, references, hyp)
        if absorbed:
            judgements.append(MappingJudgement(qid, False, f"absorbed_{absorbed}"))
            continue
        distances = {other: cer(text, hyp) for other, text in references.items()}
        own = distances[qid]
        rivals = {other: d for other, d in distances.items() if other != qid and d <= own}
        if not rivals:
            judgements.append(MappingJudgement(qid, True, "nearest_reference"))
        else:
            closest = min(rivals, key=lambda other: (rivals[other], other))
            reason = "ambiguous_tie" if rivals[closest] == own else f"closer_to_{closest}"
            judgements.append(MappingJudgement(qid, False, reason))
    return judgements


def _absorbed(qid: str, references: Dict[str, str], hyp: str) -> Optional[str]:
    """The first other question whose answer the mapped text largely contains, or None."""
    own = normalize(references[qid])
    text = normalize(hyp)
    alone = edit_distance(own, text)
    for other, ref in references.items():
        if other == qid:
            continue
        theirs = normalize(ref)
        joined = min(edit_distance(f"{own} {theirs}", text), edit_distance(f"{theirs} {own}", text))
        if joined < alone:
            return other
    return None
