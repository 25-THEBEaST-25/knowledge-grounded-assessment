"""Cheap signs that a page was hard to read, from its pixels alone. They say "look at this page", never how good the OCR is:
the thresholds (policy.py) are provisional engineering defaults, not measured on real answer sheets."""
from typing import List

import numpy as np
from PIL import Image

from backend.app.services import policy

SHARPNESS_LONG_SIDE = 1600  # edges are compared at one size: a large photo spreads the same edge over more pixels
INK_SHARE = 0.0002  # the darkest pixels looked at: a few words on an otherwise empty page are enough


def _level(gray: np.ndarray, share: float) -> int:
    """The brightness (0-255) that this share of the pixels does not exceed."""
    counts = np.bincount(gray.ravel(), minlength=256).cumsum()
    return int(np.searchsorted(counts, max(1, share * counts[-1])))


def ink_contrast(gray: np.ndarray) -> int:
    """How much darker the darkest marks are than the paper, from 0 (nothing there) to 255."""
    return _level(gray, 0.5) - _level(gray, INK_SHARE)


def has_ink(gray: np.ndarray) -> bool:
    return ink_contrast(gray) >= policy.page_min_ink()


def _sharpness(image: Image.Image, contrast: int) -> float:
    """The steepest brightness steps between neighbouring pixels, as a share of the contrast: near 1 for crisp strokes."""
    scale = min(1.0, SHARPNESS_LONG_SIDE / max(image.size))
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    a = np.asarray(image, dtype=np.int16)
    steps = [np.abs(np.diff(a, axis=axis)).astype(np.uint8) for axis in (0, 1) if a.shape[axis] > 1]
    return max((_level(s, 1 - INK_SHARE) for s in steps), default=0) / max(1, contrast)


def problems(pixels: np.ndarray, *, has_text: bool) -> List[str]:
    """What is wrong with one decoded page: TOO_SMALL, DARK, FAINT, BLURRED, BLANK or NO_TEXT. `has_text`: OCR read
    something on it."""
    image = Image.fromarray(pixels).convert("L")
    gray = np.asarray(image)
    contrast = ink_contrast(gray)
    found = []
    if max(gray.shape) < policy.page_min_long_side():
        found.append("TOO_SMALL")
    if _level(gray, 0.5) < policy.page_min_brightness():
        found.append("DARK")
    if contrast >= policy.page_min_ink():
        if contrast < policy.page_min_contrast() and "DARK" not in found:  # on dark paper nothing can be much darker
            found.append("FAINT")
        if _sharpness(image, contrast) < policy.page_min_sharpness():
            found.append("BLURRED")
    if not has_text:
        found.append("NO_TEXT" if contrast >= policy.page_min_ink() else "BLANK")
    return found
