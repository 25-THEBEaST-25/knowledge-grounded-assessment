"""Where, when and with which device a photo was taken is not stored; the picture itself stays exactly the same.
All pictures are generated here and the "place" in them is made up."""
import io
import struct
import time
import tracemalloc
import uuid
import zipfile

import numpy as np
import pytest
from PIL import Image, ImageOps, PngImagePlugin

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import photo_metadata, storage
from backend.app.services.ocr_service import decode_image
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401
from backend.tests.test_assessment_access import world  # noqa: F401

SECRET = b"SECRET-CAMERA-OWNER"
XMP = b"http://ns.adobe.com/xap/1.0/\x00<x>" + SECRET + b"</x>"


def picture() -> Image.Image:
    pixels = np.zeros((40, 64, 3), np.uint8)
    pixels[:20, :32] = (250, 10, 10)
    pixels[20:, 32:] = (10, 10, 250)
    return Image.fromarray(pixels)


def exif(orientation=None) -> Image.Exif:
    e = Image.Exif()
    e[0x010F] = SECRET.decode()  # the maker
    if orientation:
        e[0x0112] = orientation
    e.get_ifd(0x8825)[1] = "N"  # a place
    e.get_ifd(0x8825)[2] = (1.0, 2.0, 3.0)
    return e


def photo(kind: str, orientation=None) -> bytes:
    buf, extra = io.BytesIO(), {}
    if kind == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_text("Author", SECRET.decode())
        info.add_itxt("XML:com.adobe.xmp", SECRET.decode())
        extra["pnginfo"] = info
    elif kind == "WEBP":
        extra.update(xmp=XMP, lossless=True)
    else:
        extra.update(comment=SECRET, quality=90)
    picture().save(buf, kind, exif=exif(orientation), **extra)
    data = buf.getvalue()
    if kind == "JPEG":
        data = data[:2] + b"\xff\xe1" + struct.pack(">H", len(XMP) + 2) + XMP + data[2:]
    return data


def tags(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as img:
        found = img.getexif()
        return {**dict(found), **dict(found.get_ifd(0x8825))}


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
@pytest.mark.parametrize("orientation", [None, *range(1, 9)])
def test_only_the_rotation_stays_and_the_picture_is_identical(kind, orientation):
    data = photo(kind, orientation)
    assert SECRET in data and len(tags(data)) >= 3  # the test picture really has something to remove
    cleaned = photo_metadata.clean(data)
    assert SECRET not in cleaned
    assert tags(cleaned) == ({0x0112: orientation} if orientation and orientation > 1 else {})
    assert np.array_equal(decode_image(cleaned), decode_image(data))
    with Image.open(io.BytesIO(cleaned)) as img:  # and other programs turn it the same way
        assert np.array_equal(np.asarray(ImageOps.exif_transpose(img).convert("RGB")), decode_image(data))
    assert photo_metadata.clean(cleaned) == cleaned


def test_the_colour_profile_stays():
    buf = io.BytesIO()
    picture().save(buf, "JPEG", icc_profile=b"profile" * 20, exif=exif())
    with Image.open(io.BytesIO(photo_metadata.clean(buf.getvalue()))) as img:
        assert img.info["icc_profile"] == b"profile" * 20


def test_a_phones_second_picture_is_dropped():
    """Phones append another picture (a preview, a gain map) after the end of the first, with metadata of its own."""
    assert SECRET not in photo_metadata.clean(photo("JPEG") + photo("JPEG", 6))


@pytest.mark.parametrize("progressive", [False, True])
def test_progressive_jpegs(progressive):
    buf = io.BytesIO()
    picture().save(buf, "JPEG", progressive=progressive, exif=exif(6))
    cleaned = photo_metadata.clean(buf.getvalue())
    assert SECRET not in cleaned and np.array_equal(decode_image(cleaned), decode_image(buf.getvalue()))


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_file_cut_off_anywhere_never_fails(kind):
    data = photo(kind, 6)
    for end in range(0, len(data), 7):
        photo_metadata.clean(data[:end])


def test_a_picture_that_cannot_be_read_is_not_made_readable_or_lost():
    for data in (b"", b"not a picture", b"\xff\xd8\xff", b"%PDF-1.4 text", b"PK\x03\x04broken"):
        assert photo_metadata.clean(data) == data


def test_a_photo_inside_a_pdf_keeps_every_position():
    photo_bytes = photo("JPEG", 6)
    data = b"%PDF-1.4\nstream\n" + photo_bytes + b"\nendstream\n%%EOF"
    cleaned = photo_metadata.clean(data)
    assert len(cleaned) == len(data)
    assert SECRET not in cleaned.replace(b"\xff\xfe", b"")[:cleaned.find(b"\xff\xfe")]  # comments are not covered in a PDF
    start = data.index(photo_bytes)
    assert not tags(cleaned[start:start + len(photo_bytes)])
    assert cleaned.startswith(b"%PDF-1.4\nstream\n") and cleaned.endswith(b"\nendstream\n%%EOF")


def test_photos_inside_a_word_file():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "<text/>")
        z.writestr("word/media/image1.jpeg", photo("JPEG", 6))
        z.writestr("word/media/image2.png", photo("PNG"))
    with zipfile.ZipFile(io.BytesIO(photo_metadata.clean(buf.getvalue()))) as z:
        assert z.testzip() is None
        assert z.namelist() == ["word/document.xml", "word/media/image1.jpeg", "word/media/image2.png"]
        assert z.read("word/document.xml") == b"<text/>"
        for name in z.namelist()[1:]:
            assert SECRET not in z.read(name)


def zipped(name: str, content: bytes, stored: bytes = b"") -> bytes:
    buf = io.BytesIO(stored)
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, content)
    return buf.getvalue()


def cost(data: bytes) -> tuple:
    """The cleaned file, the most memory that took (MB) and the seconds: measured apart, as measuring memory takes much longer
    than the work does."""
    started = time.process_time()
    out = photo_metadata.clean(data)
    seconds = time.process_time() - started
    tracemalloc.start()
    try:
        assert photo_metadata.clean(data) == out
        return out, tracemalloc.get_traced_memory()[1] / 2**20, seconds
    finally:
        tracemalloc.stop()


def test_a_small_word_file_cannot_unpack_to_gigabytes():
    """A "picture" that is a ZIP file passed the size check of the upload, which sees only the outer file, and was unpacked too."""
    inner = zipped("word/media/image1.png", b"\x89PNG\r\n\x1a\n" + bytes(150 * 2**20))
    for data in (zipped("word/media/image1.png", inner),
                 zipped("word/media/image1.png", b"\x89PNG\r\n\x1a\n" + bytes(150 * 2**20))):
        assert len(data) < 200_000
        out, memory, _ = cost(data)
        assert out == data and memory < 5


SLOW = {
    "empty JPEG blocks": b"\xff\xd8" + b"\xff\xdb\x00\x02" * 2**20,
    "empty PNG blocks": b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sI", 0, b"IDAT", 0) * 2**19,
    "empty WebP blocks": b"RIFF\x00\x00\x00\x00WEBP" + b"VP8 \x00\x00\x00\x00" * 2**19,
    "a picture of stuffed bytes": b"\xff\xd8\xff\xda\x00\x02" + b"\xff\x00" * 2**21,
    "a picture of padding": b"\xff\xd8\xff\xda\x00\x02" + b"\xff" * 2**22,
    "blocks that claim to overlap": b"%PDF-1.7" + b"\xff\xe1\xff\xffExif\x00\x00" * 2**19,
    "small blocks side by side": b"%PDF-1.7" + b"\xff\xe1\x00\x08Exif\x00\x00" * 2**19,
    "EXIF again and again": b"\xff\xd8" + (b"\xff\xe1\x00\x10Exif\x00\x00II*\x00\x08\x00\x00\x00") * 2**18,
}


@pytest.mark.parametrize("name", SLOW)  # not the bytes: pytest would print them
def test_a_file_made_to_be_slow_is_not(name):
    data = SLOW[name]
    out, memory, seconds = cost(data)
    assert len(out) <= len(data) and memory < 40 and seconds < 5


def test_an_uploaded_photo_is_stored_and_downloaded_without_it(world):
    x, data = world["X"]["id"], photo("JPEG", 6)
    r = world["alice"].post(f"/assessments/{x}/submissions", data={"roll_no": "R070"}, files={"file": ("a.jpg", data)})
    assert r.status_code == 201, r.text
    sid = r.json()["submission_id"]

    with new_session() as db:
        path = db.get(m.Submission, uuid.UUID(sid)).storage_path
    assert SECRET not in storage.read(path)
    again = world["alice"].post(f"/assessments/{x}/submissions", data={"roll_no": "R070"}, files={"file": ("a.jpg", data)})
    assert again.json()["submission_id"] == sid  # the same photo is still recognised as the same
    (storage.root() / path).write_bytes(data)  # a sheet stored by an earlier version
    for url in (f"/submissions/{sid}/file", f"/submissions/{sid}/page/1"):
        got = world["alice"].get(url)
        assert got.status_code == 200 and SECRET not in got.content
        assert np.array_equal(decode_image(got.content), decode_image(data))
