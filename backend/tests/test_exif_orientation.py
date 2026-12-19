"""EXIF orientation is applied before OCR, so PaddleOCR sees the page the way a viewer shows it.

Fixtures are generated: an upright 60x40 image with four solid-colour quadrants, stored rotated or mirrored
with the EXIF orientation tag that should undo it. The expected stored pixels for each tag are built with
numpy from the EXIF definition, independently of the production lookup table. These tests check pixel
orientation only; they say nothing about handwriting accuracy.
"""
import io
import logging
import struct

import numpy as np
import pytest
from PIL import Image, ImageOps

from backend.app.services import ocr_service
from backend.app.services.ocr_service import EXIF_ORIENTATION_TAG, PaddleOCRBackend, decode_image

W, H = 60, 40
COLOURS = {"top_left": (220, 30, 30), "top_right": (30, 200, 30), "bottom_left": (30, 30, 220),
           "bottom_right": (240, 240, 240)}


def upright() -> np.ndarray:
    a = np.zeros((H, W, 3), dtype=np.uint8)
    a[: H // 2, : W // 2] = COLOURS["top_left"]
    a[: H // 2, W // 2 :] = COLOURS["top_right"]
    a[H // 2 :, : W // 2] = COLOURS["bottom_left"]
    a[H // 2 :, W // 2 :] = COLOURS["bottom_right"]
    return a


# EXIF orientation -> how the camera stored the upright picture (a viewer applies the inverse).
STORED = {
    2: lambda a: a[:, ::-1],                         # mirrored horizontally
    3: lambda a: np.rot90(a, 2),                     # upside down: viewer rotates 180
    4: lambda a: a[::-1],                            # mirrored vertically
    5: lambda a: a.transpose(1, 0, 2),               # transposed
    6: lambda a: np.rot90(a, 1),                     # stored 90 CCW: viewer rotates 90 clockwise
    7: lambda a: np.rot90(a, 2).transpose(1, 0, 2),  # transverse
    8: lambda a: np.rot90(a, -1),                    # stored 90 CW: viewer rotates 270 clockwise
}


def jpeg(pixels: np.ndarray, orientation=None, exif_bytes=None) -> bytes:
    img = Image.fromarray(np.ascontiguousarray(pixels))
    buf = io.BytesIO()
    if exif_bytes is not None:
        img.save(buf, format="JPEG", quality=95, exif=exif_bytes)
    elif orientation is not None:
        exif = Image.Exif()
        exif[EXIF_ORIENTATION_TAG] = orientation
        img.save(buf, format="JPEG", quality=95, exif=exif)
    else:
        img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def png(pixels: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(pixels)).save(buf, format="PNG")
    return buf.getvalue()


def quadrants(a: np.ndarray) -> dict:
    h, w = a.shape[:2]
    cells = {"top_left": a[: h // 2, : w // 2], "top_right": a[: h // 2, w // 2 :],
             "bottom_left": a[h // 2 :, : w // 2], "bottom_right": a[h // 2 :, w // 2 :]}
    # mean of the inner part of each quadrant, away from JPEG ringing at the colour edges
    return {k: c[2:-2, 2:-2].reshape(-1, 3).mean(axis=0) for k, c in cells.items()}


def assert_upright(a: np.ndarray) -> None:
    assert a.shape == (H, W, 3), f"got {a.shape}: still rotated"
    for name, mean in quadrants(a).items():
        assert np.abs(mean - COLOURS[name]).max() < 12, (name, mean)


class CapturingEngine:
    """Stands in for paddleocr.PaddleOCR: records exactly the array OCR would receive."""

    def __init__(self):
        self.seen = []

    def predict(self, image):
        self.seen.append(np.array(image, copy=True))
        return []


@pytest.fixture
def ocr_input(monkeypatch):
    """Run bytes through the production OCR entry point and return the pixels the engine received.
    Preprocessing is switched off so the pixels can be compared with the fixture directly."""
    monkeypatch.setenv("OCR_UPSCALE", "false")
    monkeypatch.setenv("OCR_AUTOCONTRAST", "false")
    engine = CapturingEngine()
    backend = PaddleOCRBackend()
    monkeypatch.setattr(backend, "_load", lambda: engine)
    monkeypatch.setattr(ocr_service, "_default_backend", backend)
    ocr_service.clear_ocr_cache()

    def run(image_bytes: bytes) -> np.ndarray:
        ocr_service.extract_text(image_bytes)
        assert len(engine.seen) == 1
        return engine.seen.pop()

    yield run
    ocr_service.clear_ocr_cache()


@pytest.mark.parametrize("orientation", [6, 3, 8], ids=["rotate-90", "rotate-180", "rotate-270"])
def test_rotated_jpeg_reaches_ocr_upright(ocr_input, orientation):
    data = jpeg(STORED[orientation](upright()), orientation)
    stored = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
    assert stored.shape[:2] != (H, W) or orientation == 3  # the fixture really is stored rotated
    with pytest.raises(AssertionError):
        assert_upright(stored)

    seen = ocr_input(data)
    assert_upright(seen)


@pytest.mark.parametrize("orientation", [2, 4, 5, 7])
def test_mirrored_orientations_are_applied_too(orientation):
    assert_upright(decode_image(jpeg(STORED[orientation](upright()), orientation)))


@pytest.mark.parametrize("orientation", range(1, 9))
def test_matches_pillow_exif_transpose(orientation):
    pixels = upright() if orientation == 1 else STORED[orientation](upright())
    data = jpeg(pixels, orientation)
    expected = np.asarray(ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB"))
    assert np.array_equal(decode_image(data), expected)


def test_jpeg_without_exif_is_decoded_exactly_as_before(ocr_input):
    data = jpeg(upright())
    assert not Image.open(io.BytesIO(data)).getexif()
    before = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))  # what decode_image used to return
    assert np.array_equal(decode_image(data), before)
    assert np.array_equal(ocr_input(data), before)


def test_png_without_exif_is_decoded_exactly_as_before(ocr_input):
    data = png(upright())
    assert np.array_equal(decode_image(data), upright())  # lossless: identical to the fixture
    assert np.array_equal(ocr_input(data), upright())


def test_orientation_1_is_left_as_stored():
    data = jpeg(upright(), 1)
    assert np.array_equal(decode_image(data), np.asarray(Image.open(io.BytesIO(data)).convert("RGB")))


@pytest.mark.parametrize("value", [0, 9, 65535], ids=["zero", "nine", "out-of-range"])
def test_invalid_orientation_values_are_ignored(value):
    data = jpeg(upright(), value)
    assert Image.open(io.BytesIO(data)).getexif().get(EXIF_ORIENTATION_TAG) == value  # really stored
    assert_upright(decode_image(data))


def test_non_integer_orientation_is_ignored():
    # hand-built little-endian TIFF IFD with one entry: Orientation (0x0112) typed ASCII, value "6"
    ifd = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 1) + struct.pack("<HHI", EXIF_ORIENTATION_TAG, 2, 2) \
        + b"6\x00\x00\x00" + struct.pack("<I", 0)
    data = jpeg(upright(), exif_bytes=b"Exif\x00\x00" + ifd)
    assert Image.open(io.BytesIO(data)).getexif().get(EXIF_ORIENTATION_TAG) == "6"  # really a string
    assert_upright(decode_image(data))


@pytest.mark.parametrize("garbage", [b"Exif\x00\x00MM\x00*\x00\x00\x00\x08\xff\xff",  # IFD claims 65535 entries
                                     b"Exif\x00\x00II*\x00\xff\xff\xff\x7f",           # IFD offset past the end
                                     b"Exif\x00\x00not tiff at all"],
                         ids=["truncated-ifd", "bad-offset", "not-tiff"])
def test_malformed_exif_block_falls_back_to_stored_pixels(ocr_input, garbage):
    data = jpeg(upright(), exif_bytes=garbage)
    assert garbage in data  # the malformed block is really in the file
    assert_upright(ocr_input(data))


def test_exif_reader_crash_falls_back_and_is_logged(monkeypatch, caplog):
    data = jpeg(STORED[6](upright()), 6)

    def broken(self):
        raise SyntaxError("corrupt EXIF")
    monkeypatch.setattr(Image.Image, "getexif", broken)
    with caplog.at_level(logging.WARNING, logger=ocr_service.logger.name):
        pixels = decode_image(data)
    assert np.array_equal(pixels, np.asarray(Image.open(io.BytesIO(data)).convert("RGB")))  # as stored
    assert "unreadable EXIF" in caplog.text


def test_upload_bytes_and_cache_key_are_untouched(ocr_input):
    data = jpeg(STORED[6](upright()), 6)
    original = bytes(data)
    ocr_input(data)
    assert data == original  # the caller's bytes (what storage holds) are never rewritten
    ocr_service.extract_text(data)  # same bytes -> served from the content-hash cache, no second OCR
    assert ocr_service._ocr_cache  # cached under the original bytes' hash


def test_size_limits_still_apply_to_rotated_images():
    big = np.zeros((10, ocr_service.MAX_IMAGE_DIMENSION + 1, 3), dtype=np.uint8)
    with pytest.raises(ocr_service.InvalidImageError, match="exceeds maximum"):
        decode_image(jpeg(big, 6))  # tagged to rotate: the limit is checked all the same


def test_bounding_boxes_are_in_upright_coordinates(monkeypatch):
    """PaddleOCR's boxes refer to the array it was given; that array (OCRResult.image) is now upright,
    so answer crops and regions line up with the page as faculty see it."""
    monkeypatch.setenv("OCR_UPSCALE", "false")
    monkeypatch.setenv("OCR_AUTOCONTRAST", "false")

    class Engine:
        def predict(self, image):
            h, w = image.shape[:2]
            return [{"rec_texts": ["x"], "rec_scores": [0.9], "rec_polys": [[[0, 0], [w, 0], [w, h], [0, h]]]}]
    backend = PaddleOCRBackend()
    monkeypatch.setattr(backend, "_load", lambda: Engine())
    result = backend.extract(jpeg(STORED[8](upright()), 8))
    assert result.image.shape == (H, W, 3) and result.lines[0].bbox == [0, 0, W, H]
