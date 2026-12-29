"""Whether a text shows anything at all to the person reading it."""
import unicodedata
from typing import Iterable, Optional, Tuple

# Letters and symbols by category, but blank on the page: Hangul fillers and the empty braille pattern.
_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def has_visible_text(text: Optional[str]) -> bool:
    """False for nothing, spaces, control and formatting characters (zero width, direction marks, soft hyphen), and
    marks that only change another character. A single letter, digit, sign or symbol is enough."""
    return any(ch not in _BLANK and unicodedata.category(ch)[0] not in "CZM" for ch in text or "")


def empty_model_answers(answers: Iterable[Tuple[str, Optional[str]]]) -> Optional[str]:
    """Why these (question id, model answer) pairs cannot be used to judge a student, or None when all have a text."""
    empty = [question_id for question_id, text in answers if not has_visible_text(text)]
    return f"The model answer of {', '.join(empty)} is empty. Enter its text first." if empty else None
