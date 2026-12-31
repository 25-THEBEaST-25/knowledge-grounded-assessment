"""Cheap signs that a page was hard to read, from its pixels alone. They say "look at this page", never how good the OCR is:
the thresholds (policy.py) are provisional engineering defaults, not measured on real answer sheets."""
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFilter

from backend.app.services import policy

SHARPNESS_LONG_SIDE = 1600  # edges are compared at one size: a large photo spreads the same edge over more pixels
INK_SHARE = 0.0002  # the darkest pixels looked at: a few words on an otherwise empty page are enough


def level(gray: np.ndarray, share: float) -> int:
    """The brightness (0-255) that this share of the pixels does not exceed."""
    counts = np.bincount(gray.ravel(), minlength=256).cumsum()
    return int(np.searchsorted(counts, max(1, share * counts[-1])))


def stretch_cutoff(gray: np.ndarray) -> Optional[Tuple[float, float]]:
    """The percentage of darkest and lightest pixels to ignore when the contrast is stretched for OCR, or None if there is
    nothing to stretch. Normally 1% each. With only a few words on the page the darkest 1% is mostly paper: ignoring it would
    make the noise of the paper as black as the writing."""
    dark = 0.01
    if level(gray, 0.5) - level(gray, dark) < policy.page_min_ink():
        dark = INK_SHARE
    if level(gray, 0.99) - level(gray, dark) < policy.page_min_ink():
        return None
    return dark * 100, 1


def ink_contrast(gray: np.ndarray) -> int:
    """How much darker the darkest marks are than the paper, from 0 (nothing there) to 255."""
    return level(gray, 0.5) - level(gray, INK_SHARE)


def has_ink(gray: np.ndarray) -> bool:
    return ink_contrast(gray) >= policy.page_min_ink()


def _sharpness(image: Image.Image, contrast: int) -> float:
    """The steepest brightness steps between neighbouring pixels, as a share of the contrast: near 1 for crisp strokes."""
    scale = min(1.0, SHARPNESS_LONG_SIDE / max(image.size))
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    a = np.asarray(image, dtype=np.int16)
    steps = [np.abs(np.diff(a, axis=axis)).astype(np.uint8) for axis in (0, 1) if a.shape[axis] > 1]
    return max((level(s, 1 - INK_SHARE) for s in steps), default=0) / max(1, contrast)


def problems(pixels: np.ndarray, *, has_text: bool) -> List[str]:
    """What is wrong with one decoded page: TOO_SMALL, DARK, FAINT, BLURRED, BLANK or NO_TEXT. `has_text`: OCR read
    something on it."""
    image = Image.fromarray(pixels).convert("L")
    gray = np.asarray(image)
    contrast = ink_contrast(gray)
    found = []
    if max(gray.shape) < policy.page_min_long_side():
        found.append("TOO_SMALL")
    if level(gray, 0.5) < policy.page_min_brightness():
        found.append("DARK")
    if contrast >= policy.page_min_ink():
        if contrast < policy.page_min_contrast() and "DARK" not in found:  # on dark paper nothing can be much darker
            found.append("FAINT")
        if _sharpness(image, contrast) < policy.page_min_sharpness():
            found.append("BLURRED")
    if not has_text:
        found.append("NO_TEXT" if contrast >= policy.page_min_ink() else "BLANK")
    return found


def is_sideways(lines: Sequence) -> bool:
    """Whether OCR's boxes stand upright instead of lying along a line: the page was scanned or photographed on its side. It is only
    named. An upside-down page cannot be told this way. Single characters are taller than wide on any page and do not count."""
    boxes = [line.bbox for line in lines if len(line.text) > 1]
    standing = sum(box[3] - box[1] > 1.5 * (box[2] - box[0]) for box in boxes)
    return len(boxes) >= 3 and standing >= policy.page_sideways_share() * len(boxes)


def _long_runs(mask: np.ndarray, length: int) -> np.ndarray:
    """The marks that go on for `length` pixels along a row: ruled lines and borders, not letters."""
    if mask.shape[1] < length:
        return np.zeros_like(mask)
    total = np.cumsum(np.pad(mask, ((0, 0), (1, 0))), axis=1, dtype=np.int32)
    starts = np.pad((total[:, length:] - total[:, :-length]) == length, ((0, 0), (0, length - 1)))
    begun = np.cumsum(np.pad(starts, ((0, 0), (length, 0))), axis=1, dtype=np.int32)
    return begun[:, length:] > begun[:, :-length]


def has_unread_ink(pixels: np.ndarray, boxes: Sequence[Sequence[int]], size: Sequence[int]) -> bool:
    """Whether there is clearly more drawn on the page than OCR put boxes around: lines it passed over, or a drawing. `size`:
    width and height of the image in which the boxes are measured."""
    image = Image.fromarray(pixels).convert("L")
    contrast = ink_contrast(np.asarray(image))
    if contrast < policy.page_min_ink() or not boxes:
        return False
    scale = min(1.0, SHARPNESS_LONG_SIDE / max(image.size))
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.BOX)
    paper = np.asarray(image.filter(ImageFilter.BoxBlur(25)), dtype=np.int16)  # of this place: a shadow is not writing
    ink = paper - np.asarray(image, dtype=np.int16) > 0.3 * contrast
    ink &= ~(_long_runs(ink, 60) | _long_runs(ink.T, 60).T)
    across, down = image.width / size[0], image.height / size[1]
    margin = 0.4 * float(np.median([box[3] - box[1] for box in boxes])) * down  # of handwriting reaches out of its box
    unread = ink.copy()
    for x0, y0, x1, y1 in boxes:
        unread[max(0, int(y0 * down - margin)):int(y1 * down + margin) + 1, max(0, int(x0 * across - margin)):int(x1 * across + margin) + 1] = False
    left = int(unread.sum())
    read = int(ink.sum()) - left
    return left > policy.page_max_unread_ink() * (left + read) and left > 1.5 * read / len(boxes)
