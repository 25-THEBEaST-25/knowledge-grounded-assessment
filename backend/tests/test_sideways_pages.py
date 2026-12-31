"""A page that was scanned or photographed on its side is named: OCR reads scraps from it, and nobody should have to guess why.

With the real engine every box stood upright on printed sheets turned by 90 or 270 degrees, and 12 of 13 on a turned page of real
handwriting; not one did on the same pages the right way up (docs/handwriting-validation.md)."""
import pytest

from backend.app.services import answer_sheet, page_quality
from backend.app.services.ocr_service import OCRLine, build_result
from backend.tests.test_multimodal_answers import encoded, picture

LYING, STANDING = [100, 100, 900, 140], [100, 100, 140, 900]


def lines(*boxes, text="read"):
    return [OCRLine(text, 0.7, box) for box in boxes]


@pytest.mark.parametrize("found, sideways", [
    (lines(STANDING, STANDING, STANDING), True),
    (lines(*[STANDING] * 12, LYING), True),           # as on the turned page of handwriting
    (lines(LYING, LYING, LYING), False),
    (lines(*[LYING] * 9, STANDING), False),           # a note along the margin
    (lines(STANDING, STANDING), False),               # too little to say
    (lines(*[STANDING] * 5, text="1"), False),        # a single figure or letter is taller than wide
    (lines(*[[100, 100, 140, 150]] * 5), False),      # "b)" in large handwriting: a little taller than wide
    (lines(*[[0, 0, 0, 0]] * 5), False),              # typed text has no place on a page
    ([], False),
])
def test_boxes_that_stand_upright_mean_a_page_on_its_side(found, sideways):
    assert page_quality.is_sideways(found) is sideways


def test_faculty_are_told_which_page_it_is():
    page = encoded(picture("a", "b", "c"))
    read = answer_sheet._read_images("page", {1: page, 2: page}, lambda _: next(results))
    assert ["SIDEWAYS" in part.problems for part in read] == [False, True]


results = iter([build_result(lines(LYING, LYING, LYING), "fake"), build_result(lines(STANDING, STANDING, STANDING), "fake")])
