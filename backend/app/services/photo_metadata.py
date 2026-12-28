"""Takes out of an uploaded file what a camera wrote about the person: place, time, device, owner.

The picture itself is not touched: its compressed data is copied byte for byte, never decoded and encoded again. Of the
metadata only what is needed to show it correctly stays: the rotation, the colour profile and the resolution.

JPEG, PNG and WebP are taken apart into their blocks and put together again from a list of allowed ones, so an unknown kind
of block is left out. Pictures inside a Word file are treated the same way. Inside a PDF the metadata of photos is
overwritten with zeros in place, because a PDF records the position of everything in it.

Not covered: the document properties of a PDF or Word file (its author, for example), and a photo that a PDF program
compressed a second time. docs/security.md says so."""
import io
import logging
import re
import struct
import zipfile
import zlib
from typing import Optional

from PIL import Image

logger = logging.getLogger(__name__)
_ORIENTATION = 0x0112
_EXIF = b"Exif\x00\x00"


class _Unreadable(ValueError):
    pass


def _orientation(exif: bytes) -> Optional[bytes]:
    """A new EXIF block with nothing but the rotation, or None if the picture is upright or its EXIF is damaged."""
    try:
        found = Image.Exif()
        found.load(exif if exif.startswith(_EXIF) else _EXIF + exif)
        value = found.get(_ORIENTATION)
        if not isinstance(value, int) or not 2 <= value <= 8:
            return None
        new = Image.Exif()
        new[_ORIENTATION] = value
        return _EXIF + new.tobytes().removeprefix(_EXIF)
    except Exception:  # damaged EXIF: Pillow raises many kinds; ocr_service then reads the picture as stored, too
        return None


# ---------- JPEG ----------
def _jpeg_allowed(marker: int, body: bytes) -> bool:
    if marker == 0xE0:
        return body.startswith(b"JFIF\x00")
    if marker == 0xE2:
        return body.startswith(b"ICC_PROFILE\x00")
    if marker == 0xEE:
        return body.startswith(b"Adobe")  # says how the colours are stored
    return not (0xE0 <= marker <= 0xEF or marker == 0xFE)  # other application blocks and comments


def _jpeg(data: bytes) -> bytes:
    out, at, rotation, size = [b"\xff\xd8"], 2, None, len(data)
    while True:
        while at < size and data[at] == 0xFF and at + 1 < size and data[at + 1] == 0xFF:
            at += 1  # padding before a marker
        if at + 1 >= size or data[at] != 0xFF:
            raise _Unreadable("no marker")
        marker = data[at + 1]
        if marker == 0xD9:
            out.append(b"\xff\xd9")
            break  # what follows is not this picture: a phone's second picture, with metadata of its own
        if at + 4 > size:
            raise _Unreadable("cut off")
        length = struct.unpack(">H", data[at + 2:at + 4])[0]
        body = data[at + 4:at + 2 + length]
        if length < 2 or len(body) != length - 2:
            raise _Unreadable("cut off")
        if marker == 0xE1 and body.startswith(_EXIF) and rotation is None:
            rotation = _orientation(body)
        if _jpeg_allowed(marker, body):
            out.append(data[at:at + 2 + length])
        at += 2 + length
        if marker == 0xDA:  # the compressed picture follows, up to the next real marker
            start = at
            while True:
                at = data.find(b"\xff", at)
                if at < 0 or at + 1 >= size:  # a photo that was cut off: keep what there is of it
                    out.append(data[start:])
                    return _with_rotation(out, rotation)
                if data[at + 1] == 0 or 0xD0 <= data[at + 1] <= 0xD7:
                    at += 2
                elif data[at + 1] == 0xFF:
                    at += 1
                else:
                    break
            out.append(data[start:at])
    return _with_rotation(out, rotation)


def _with_rotation(out: list, rotation: Optional[bytes]) -> bytes:
    if rotation:
        at = 2 if len(out) > 1 and out[1].startswith(b"\xff\xe0") else 1  # JFIF comes first
        out.insert(at, b"\xff\xe1" + struct.pack(">H", len(rotation) + 2) + rotation)
    return b"".join(out)


# ---------- PNG ----------
_PNG_START = b"\x89PNG\r\n\x1a\n"
_PNG_ALLOWED = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT", b"bKGD",
                b"pHYs", b"acTL", b"fcTL", b"fdAT"}


def _png(data: bytes) -> bytes:
    out, at, rotation = [], len(_PNG_START), None
    while at + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if at + 12 + length > len(data):
            break
        if kind == b"eXIf":
            rotation = _orientation(data[at + 8:at + 8 + length])
        elif kind in _PNG_ALLOWED:
            out.append(data[at:at + 12 + length])
        at += 12 + length
        if kind == b"IEND":
            break
    if not out or not out[0][4:8] == b"IHDR":
        raise _Unreadable("no header")
    if out[-1][4:8] != b"IEND" and data[at + 4:at + 8] == b"IDAT":
        out.append(data[at:])  # cut off inside the picture: keep what there is of it
    if rotation:
        body = b"eXIf" + rotation.removeprefix(_EXIF)
        out.insert(1, struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body)))
    return _PNG_START + b"".join(out)


# ---------- WebP ----------
_WEBP_ALLOWED = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}


def _webp(data: bytes) -> bytes:
    out, at, rotation = [], 12, None
    while at + 8 <= len(data):
        kind, length = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        end = at + 8 + length + (length & 1)
        if kind == b"EXIF":
            rotation = _orientation(data[at + 8:at + 8 + length])
        elif kind in _WEBP_ALLOWED:
            out.append(bytearray(data[at:end]))
        at = end
    if not out:
        raise _Unreadable("no picture")
    if out[0][:4] == b"VP8X" and len(out[0]) >= 9:
        out[0][8] = out[0][8] & ~0x0C | (0x08 if rotation else 0)  # which of EXIF and XMP are present
        if rotation:
            body = rotation.removeprefix(_EXIF)
            out.append(b"EXIF" + struct.pack("<I", len(body)) + body + b"\x00" * (len(body) & 1))
    chunks = b"".join(out)
    return b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WEBP" + chunks


# ---------- files with pictures inside ----------
_PDF_PHOTO = re.compile(rb"\xff(?:\xe1(..)(?:Exif\x00\x00|http://ns\.adobe\.com/)|\xed(..)Photoshop 3\.0\x00)", re.S)


def _pdf(data: bytes) -> bytes:
    out = None
    for found in _PDF_PHOTO.finditer(data):
        length = struct.unpack(">H", found.group(1) or found.group(2))[0]
        out = out or bytearray(data)
        start, end = found.start() + 4, min(len(data), found.start() + 2 + length)
        out[start:end] = b"\x00" * (end - start)
    return bytes(out) if out else data


def _docx(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as old:
        changed = {}
        for info in old.infolist():
            if info.filename.startswith("word/media/"):  # not the preview that comes with a template
                picture = old.read(info)
                cleaned = clean(picture)
                if cleaned != picture:
                    changed[info.filename] = cleaned
        if not changed:
            return data
        new = io.BytesIO()
        with zipfile.ZipFile(new, "w") as target:
            for info in old.infolist():
                target.writestr(info, changed.get(info.filename) or old.read(info), compress_type=info.compress_type)
        return new.getvalue()


def clean(data: bytes) -> bytes:
    """The same file without the camera's metadata. A file of another kind, or a damaged one, comes back with the metadata
    that can be recognised overwritten; whether it can be read at all is checked elsewhere."""
    try:
        if data.startswith(b"\xff\xd8"):
            return _jpeg(data)
        if data.startswith(_PNG_START):
            return _png(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data)
        if data.startswith(b"PK\x03\x04"):
            return _docx(data)
    except (_Unreadable, struct.error, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as exc:
        logger.warning("Metadata of a damaged file is overwritten in place: %s", type(exc).__name__)
    return _pdf(data)
