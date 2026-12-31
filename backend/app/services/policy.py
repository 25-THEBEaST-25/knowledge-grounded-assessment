"""Confidence/review policy. Thresholds are PROVISIONAL engineering defaults
(configurable via env), not calibrated probabilities -- they need validating
against faculty-labelled examples. Model-reported confidence is a hint only."""
import os
from dataclasses import dataclass, field
from typing import List


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def high_threshold() -> float:
    return _f("CONF_HIGH", 0.90)


def review_threshold() -> float:
    return _f("CONF_REVIEW_RECOMMENDED", 0.75)


def ocr_flag_threshold() -> float:
    return _f("CONF_OCR_FLAG", 0.80)


# Page quality (page_quality.py). Below one of these a page is flagged for a person; nothing is refused or marked by them.
def page_min_long_side() -> float:
    """Pixels of the longer side: below this, handwriting is only a few pixels high."""
    return _f("PAGE_MIN_LONG_SIDE", 600)


def page_min_brightness() -> float:
    """Median brightness (0-255): below this the paper itself is dark."""
    return _f("PAGE_MIN_BRIGHTNESS", 80)


def page_min_contrast() -> float:
    """Brightness between paper and the darkest marks (0-255): below this the writing is faint."""
    return _f("PAGE_MIN_CONTRAST", 60)


def page_min_ink() -> float:
    """The same difference, below which there is no writing at all, only paper."""
    return _f("PAGE_MIN_INK", 20)


def line_flag_threshold() -> float:
    """OCR confidence below which one line alone flags its answer: the average of a long answer would hide it."""
    return _f("CONF_LINE_FLAG", 0.5)


def page_max_unread_ink() -> float:
    """The share of the ink on a page that may lie outside everything OCR read. Above it something was passed over."""
    return _f("PAGE_MAX_UNREAD_INK", 0.3)


def page_sideways_share() -> float:
    """The share of the text boxes that are clearly taller than wide, from which a page counts as lying on its side."""
    return _f("PAGE_SIDEWAYS_SHARE", 0.7)


def page_min_sharpness() -> float:
    """Steepest brightness step between neighbouring pixels, as a share of the contrast: below this the page is blurred."""
    return _f("PAGE_MIN_SHARPNESS", 0.15)


def pdf_text_min_unread_words() -> float:
    """Words of a PDF page's text layer that OCR did not read, from which on the sheet may be flagged..."""
    return _f("PDF_TEXT_MIN_UNREAD_WORDS", 5)


def pdf_text_max_unread_share() -> float:
    """...if they are also more than this share of the layer's words."""
    return _f("PDF_TEXT_MAX_UNREAD_SHARE", 0.2)


def second_reading_enabled() -> bool:
    """Whether the AI reads each answer twice. Only a clear "off" turns this check off: a typo or an empty value does not."""
    return os.getenv("SECOND_READING_ENABLED", "").strip().lower() not in {"0", "false", "no", "off"}


def visual_evaluation_enabled() -> bool:
    """Whether pictures of a student's answer may be sent to the AI provider. The opposite of the setting above: only a clear
    "on" turns this on, so a typo or an empty value sends nothing."""
    return os.getenv("VISUAL_EVALUATION_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def working_evaluation_enabled() -> bool:
    """Whether the AI may judge mathematical working and program code from the text that was read. Off unless clearly on, like
    pictures, but for another reason: nobody has measured how well it does, and formulas are what OCR reads worst."""
    return os.getenv("WORKING_EVALUATION_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class ConfidenceAssessment:
    overall: float
    band: str  # HIGH_CANDIDATE | REVIEW_RECOMMENDED | REVIEW_MANDATORY
    mandatory_review: bool
    reasons: List[str] = field(default_factory=list)


def assess_confidence(*, ocr: float, mapping: float, evaluator: float, hard_flags: List[str]) -> ConfidenceAssessment:
    """Overall = min of the three (conservative: one weak link caps the result).
    Any hard flag forces mandatory review regardless of the numbers. Even a
    HIGH_CANDIDATE is only a candidate: publication is a separate faculty act."""
    overall = round(max(0.0, min(1.0, min(ocr, mapping, evaluator))), 4)
    reasons = list(hard_flags)
    if ocr < ocr_flag_threshold():
        reasons.append("LOW_OCR_CONFIDENCE")
    if mapping < review_threshold():
        reasons.append("UNCERTAIN_QUESTION_MAPPING")
    if overall >= high_threshold():
        band = "HIGH_CANDIDATE"
    elif overall >= review_threshold():
        band = "REVIEW_RECOMMENDED"
    else:
        band = "REVIEW_MANDATORY"
    mandatory = bool(reasons) or band == "REVIEW_MANDATORY"
    if band == "REVIEW_MANDATORY" and "LOW_OVERALL_CONFIDENCE" not in reasons:
        reasons.append("LOW_OVERALL_CONFIDENCE")
    return ConfidenceAssessment(overall, band, mandatory, sorted(set(reasons)))
