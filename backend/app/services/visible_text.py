"""Whether a text shows anything at all to the person reading it."""
import unicodedata
from typing import Optional

# Letters and symbols by category, but blank on the page: Hangul fillers and the empty braille pattern.
_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def has_visible_text(text: Optional[str]) -> bool:
    """False for nothing, spaces, control and formatting characters (zero width, direction marks, soft hyphen), and
    marks that only change another character. A single letter, digit, sign or symbol is enough."""
    return any(ch not in _BLANK and unicodedata.category(ch)[0] not in "CZM" for ch in text or "")
